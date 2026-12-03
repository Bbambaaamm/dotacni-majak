import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import httpx

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "connectors" / "opzp" / "src"))
sys.path.insert(0, str(ROOT / "pipelines" / "ingestion" / "src"))

sys.path.insert(0, str(ROOT / "scripts"))
from local_ingest_opzp import OpzpGrantNormalizer
from dotacni_majak_ingestion.snapshot import LocalRawSnapshotStore
from dotacni_majak_opzp import OpzpAdapter
from dotacni_majak_source_sdk import AdapterContext, GuardedHttpClient


LISTING = (
    ROOT / "connectors" / "opzp" / "fixtures" / "listing.html"
).read_text(encoding="utf-8")
DETAIL = (
    ROOT / "connectors" / "opzp" / "fixtures" / "call-108.html"
).read_text(encoding="utf-8")


async def public_resolver(host: str, port: int) -> list[str]:
    return ["93.184.216.34"]


async def no_sleep(_: float) -> None:
    return None


class OpzpAdapterTest(unittest.IsolatedAsyncioTestCase):
    def make_handler(self):
        async def handler(request: httpx.Request) -> httpx.Response:
            path = request.url.path.rstrip("/")
            if path == "/nabidka-dotaci":
                return httpx.Response(
                    200,
                    text=LISTING,
                    headers={"content-type": "text/html; charset=UTF-8"},
                    request=request,
                )
            if path == "/dotace/108-vyzva":
                return httpx.Response(
                    200,
                    text=DETAIL,
                    headers={"content-type": "text/html; charset=UTF-8"},
                    request=request,
                )
            if path.startswith("/files/documents/"):
                return httpx.Response(
                    200,
                    content=b"%PDF-1.7 OPZP fixture",
                    headers={"content-type": "application/pdf"},
                    request=request,
                )
            return httpx.Response(404, request=request)

        return handler

    async def make_context(self, tmp):
        client = GuardedHttpClient(
            allowed_hosts={
                "opzp.cz",
                "www.opzp.cz",
                "2021-2027.opzp.cz",
            },
            resolver=public_resolver,
            sleeper=no_sleep,
            transport=httpx.MockTransport(self.make_handler()),
        )
        ctx = AdapterContext(
            run_id="opzp-test",
            http=client,
            logger=None,
            budget=None,
            snapshots=LocalRawSnapshotStore(tmp),
            now=datetime(2026, 9, 23, 8, 0, tzinfo=timezone.utc),
        )
        return client, ctx

    async def test_discovery_parses_and_deduplicates_calls(self):
        with tempfile.TemporaryDirectory() as tmp:
            client, ctx = await self.make_context(tmp)
            try:
                page = await OpzpAdapter().discover(ctx, None)
            finally:
                await client.aclose()

        self.assertTrue(page.is_complete)
        self.assertEqual(page.total_hint, 2)
        self.assertEqual(
            [item.external_id for item in page.items],
            ["OPZP-108", "OPZP-109"],
        )
        self.assertTrue(
            all("listing_snapshot_id" in item.metadata for item in page.items)
        )

    async def test_detail_parses_core_fields_and_documents(self):
        with tempfile.TemporaryDirectory() as tmp:
            client, ctx = await self.make_context(tmp)
            try:
                adapter = OpzpAdapter()
                page = await adapter.discover(ctx, None)
                item = next(
                    candidate
                    for candidate in page.items
                    if candidate.external_id == "OPZP-108"
                )
                result = await adapter.fetch_record(ctx, item)
            finally:
                await client.aclose()

        record = result.record
        self.assertIsNotNone(record)
        self.assertEqual(record.native_status, "OPEN")
        self.assertEqual(record.raw_fields["allocationCzk"], 60_000_000)
        self.assertEqual(record.raw_fields["callType"], "Průběžná")
        self.assertEqual(len(record.raw_fields["applicants"]), 4)
        self.assertIn(
            "Veřejnoprávní instituce",
            record.raw_fields["applicants"],
        )
        self.assertEqual(record.raw_fields["submissionOpenAt"], "2026-03-04")
        self.assertEqual(record.raw_fields["submissionCloseAt"], "2026-11-18")
        self.assertTrue(record.snapshot_ids)
        self.assertEqual(len(record.artifacts), 2)
        self.assertEqual(
            {artifact.role for artifact in record.artifacts},
            {"CALL_DOCUMENT", "GUIDELINES"},
        )

    async def test_mixed_date_range_keeps_explicit_time_through_normalization(self):
        detail = DETAIL.replace("4. 3. 2026 - 18. 11. 2026", "4. 3. 2026 – 18. 11. 2026 15:06:34")
        with tempfile.TemporaryDirectory() as tmp, patch(__name__ + ".DETAIL", detail):
            client, ctx = await self.make_context(tmp)
            try:
                adapter = OpzpAdapter()
                item = (await adapter.discover(ctx, None)).items[0]
                record = (await adapter.fetch_record(ctx, item)).record
                grant = OpzpGrantNormalizer().normalize(item, record, ctx.now)
            finally:
                await client.aclose()
        self.assertEqual(grant.submission_open_at, "2026-03-04")
        self.assertEqual(grant.submission_close_at, "2026-11-18T14:06:34+00:00")

    async def test_public_layout_publishes_only_scoped_text_and_declared_status(self):
        html = DETAIL.replace(
            "<h1>", '<div class="banner__title">'
        ).replace("</h1>", "</div>").replace(
            "<p>", '<div class="call__perex">'
        ).replace("</p>", "</div>").replace(
            "<h2>", '<div class="call__heading">'
        ).replace("</h2>", "</div>").replace(
            "Stav čerpání výzev</div>",
            "Stav čerpání výzev</div><ul><li>Unrelated navigation</li></ul>",
        )
        with tempfile.TemporaryDirectory() as tmp, patch(__name__ + ".DETAIL", html):
            client, ctx = await self.make_context(tmp)
            try:
                adapter = OpzpAdapter()
                item = (await adapter.discover(ctx, None)).items[0]
                record = (await adapter.fetch_record(ctx, item)).record
                grant = OpzpGrantNormalizer().normalize(item, record, ctx.now)
                grant.validate()
                raw = LocalRawSnapshotStore(tmp).load_by_snapshot_id(grant.raw_snapshot_id)
                self.assertEqual(raw.sha256, grant.content_hash)
                self.assertEqual(raw.source_url, str(item.detail_url))
            finally:
                await client.aclose()
        self.assertEqual(grant.title, "108. výzva – Prevence a řízení antropogenních rizik")
        self.assertEqual(len(grant.document_links), 2)
        self.assertTrue(all(url.startswith("https://opzp.cz/") for _, url in grant.document_links))
        self.assertTrue(any("Text výzvy" in title for title, _ in grant.document_links))
        self.assertIn("monitoringu", grant.summary)
        self.assertIn("Veřejnoprávní instituce", grant.applicant_types_text)
        self.assertNotIn("Unrelated navigation", grant.applicant_types_text)
        self.assertEqual(grant.status, "OPEN")
        self.assertEqual(grant.currency_code, "CZK")
        no_currency = record.model_copy(update={"raw_fields": {**record.raw_fields, "allocationCzk": None}})
        grant = OpzpGrantNormalizer().normalize(item, no_currency, ctx.now)
        grant.validate()
        self.assertIsNone(grant.currency_code)
        # A date-derived OPEN hint is deliberately insufficient.
        no_status = record.model_copy(update={"raw_fields": {**record.raw_fields, "officialStatusText": None}})
        with self.assertRaisesRegex(ValueError, "declared status"):
            OpzpGrantNormalizer().normalize(item, no_status, ctx.now)

    async def test_artifact_is_snapshotted(self):
        with tempfile.TemporaryDirectory() as tmp:
            client, ctx = await self.make_context(tmp)
            try:
                adapter = OpzpAdapter()
                page = await adapter.discover(ctx, None)
                item = next(
                    candidate
                    for candidate in page.items
                    if candidate.external_id == "OPZP-108"
                )
                record = (await adapter.fetch_record(ctx, item)).record
                artifact = next(
                    document
                    for document in record.artifacts
                    if document.role == "CALL_DOCUMENT"
                )
                result = await adapter.fetch_artifact(ctx, artifact)
            finally:
                await client.aclose()

        self.assertEqual(result.state.value, "MODIFIED")
        self.assertEqual(result.mime_type, "application/pdf")
        self.assertTrue(result.snapshot_id)
        self.assertGreater(result.size_bytes or 0, 0)


if __name__ == "__main__":
    unittest.main()
