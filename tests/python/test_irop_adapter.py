import json
import sys
import tempfile
import unittest
from unittest.mock import patch
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path

import httpx
from openpyxl import Workbook

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "connectors" / "irop" / "src"))
sys.path.insert(0, str(ROOT / "pipelines" / "ingestion" / "src"))

from dotacni_majak_ingestion.snapshot import LocalRawSnapshotStore
sys.path.insert(0, str(ROOT / "scripts"))
from local_ingest_programme import ProgrammeNormalizer
from dotacni_majak_irop import IropAdapter
from dotacni_majak_source_sdk import AdapterContext, GuardedHttpClient


LISTING = (
    ROOT / "connectors" / "irop" / "fixtures" / "listing.html"
).read_text(encoding="utf-8")


def listing_page(numbers: list[int], *, more: bool = False) -> str:
    cards = "".join(
        f'<li class="js-ajax-item"><a href="/Vyzvy-2021-2027/Vyzvy/{number}vyzvaIROP">'
        f'{number}. výzva IROP - Základní školy - SC 4.1 (ITI) '
        'Příjem žádostí: 15. 12. 2022 - 31. 12. 2027 Otevřená</a></li>'
        for number in numbers
    )
    marker = (
        '<span class="js-more" data-target="/Systemove-stranky/Ajax-pages/VyzvyAJAX2021New" '
        'data-count="10" data-page="2">Načíst další</span>' if more else ""
    )
    return f'<h1>Výzvy IROP 2021-2027</h1><ul class="list js-ajax-list">{cards}</ul>{marker}'
DETAIL = (
    ROOT / "connectors" / "irop" / "fixtures" / "call-120.html"
).read_text(encoding="utf-8")
DETAIL_37 = (
    ROOT / "connectors" / "irop" / "fixtures" / "call-37.html"
).read_text(encoding="utf-8")


def workbook_bytes() -> bytes:
    workbook = Workbook()
    ws = workbook.active
    ws.title = "Výzvy"
    ws.append(["Název", "Detail"])
    ws.append(["120. výzva IROP - Kybernetická bezpečnost II.", "Detail"])
    ws["B2"].hyperlink = (
        "https://irop.gov.cz/cs/vyzvy-2021-2027/vyzvy/120vyzvairop"
    )
    ws.append(["122. výzva IROP - Bezemisní vozidla", "Detail"])
    ws["B3"].hyperlink = (
        "https://irop.gov.cz/cs/vyzvy-2021-2027/vyzvy/122vyzvairop"
    )
    data = BytesIO()
    workbook.save(data)
    workbook.close()
    return data.getvalue()


async def public_resolver(host: str, port: int) -> list[str]:
    return ["93.184.216.34"]


async def no_sleep(_: float) -> None:
    return None


class IropAdapterTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.ajax_pages: dict[int, str] = {}
        self.ajax_fail_page: int | None = None

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.rstrip("/").casefold()
        if path == "/cs/vyzvy-2021-2027":
            return httpx.Response(
                200,
                text=LISTING,
                headers={"content-type": "text/html; charset=UTF-8"},
                request=request,
            )
        if path == "/cs/systemove-stranky/ajax-pages/vyzvyajax2021new":
            page_number = int(request.url.params.get("page", "0"))
            if page_number == self.ajax_fail_page:
                return httpx.Response(503, request=request)
            body = self.ajax_pages.get(page_number)
            return httpx.Response(
                200 if body is not None else 404,
                text=body or "",
                headers={"content-type": "text/html; charset=UTF-8"},
                request=request,
            )
        if path == "/media/calendar/irop.xlsx":
            return httpx.Response(
                200,
                content=workbook_bytes(),
                headers={
                    "content-type": (
                        "application/vnd.openxmlformats-officedocument."
                        "spreadsheetml.sheet"
                    )
                },
                request=request,
            )
        if path.endswith("/120vyzvairop") or path.endswith("/122vyzvairop"):
            return httpx.Response(
                200,
                text=DETAIL,
                headers={"content-type": "text/html; charset=UTF-8"},
                request=request,
            )
        if path.endswith("/37vyzvairop"):
            return httpx.Response(
                200,
                text=DETAIL_37,
                headers={"content-type": "text/html; charset=UTF-8"},
                request=request,
            )
        if path.startswith("/media/files/"):
            mime = "application/zip" if path.endswith(".zip") else "application/pdf"
            return httpx.Response(
                200,
                content=b"fixture",
                headers={"content-type": mime},
                request=request,
            )
        return httpx.Response(404, request=request)

    async def context(self, tmp):
        client = GuardedHttpClient(
            allowed_hosts={"irop.gov.cz", "www.irop.gov.cz"},
            resolver=public_resolver,
            sleeper=no_sleep,
            transport=httpx.MockTransport(self.handler),
        )
        return client, AdapterContext(
            run_id="irop-test",
            http=client,
            logger=None,
            budget=None,
            snapshots=LocalRawSnapshotStore(tmp),
            now=datetime(2026, 9, 23, 12, 0, tzinfo=timezone.utc),
        )

    async def test_discovery_uses_calendar_and_html_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            client, ctx = await self.context(tmp)
            try:
                page = await IropAdapter().discover(ctx, None)
            finally:
                await client.aclose()

        self.assertEqual(page.total_hint, 3)
        ids = {item.external_id for item in page.items}
        self.assertIn("IROP-120", ids)
        self.assertIn("IROP-122", ids)
        i120 = next(i for i in page.items if i.external_id == "IROP-120")
        i122 = next(i for i in page.items if i.external_id == "IROP-122")
        self.assertEqual(i120.native_status_hint, "OPEN")
        self.assertTrue(i120.metadata["calendar_snapshot_id"])
        self.assertNotIn("listing_snapshot_id", i122.metadata)

    async def test_postback_calendar_falls_back_to_public_html(self):
        html = LISTING.replace("/media/calendar/irop.xlsx", "javascript:__doPostBack('calendar','')")
        with patch(__name__ + ".LISTING", html), tempfile.TemporaryDirectory() as tmp:
            client, ctx = await self.context(tmp)
            try:
                page = await IropAdapter().discover(ctx, None)
            finally:
                await client.aclose()
        self.assertEqual({i.external_id for i in page.items}, {"IROP-118", "IROP-120"})
        self.assertTrue(all(i.metadata.get("listing_snapshot_id") for i in page.items))
        self.assertTrue(all("calendar_snapshot_id" not in i.metadata for i in page.items))

    async def test_official_ajax_pages_reach_irop_37_and_stop_on_repeated_final_set(self):
        first = listing_page(list(range(120, 110, -1)), more=True)
        for number in range(2, 7):
            high = 120 - 10 * (number - 1)
            self.ajax_pages[number] = listing_page(list(range(high, high - 10, -1)))
        final = listing_page([60, 59, 58, 57, 56, 55, 54, 53, 52, 37])
        self.ajax_pages[7] = final
        self.ajax_pages[8] = final  # The live endpoint repeats its final ten cards.
        with patch(__name__ + ".LISTING", first), tempfile.TemporaryDirectory() as tmp:
            client, ctx = await self.context(tmp)
            try:
                page = await IropAdapter().discover(ctx, None)
            finally:
                await client.aclose()
            snapshots = [json.loads(path.read_text(encoding="utf-8")) for path in Path(tmp).rglob("*.json")]

        self.assertTrue(page.is_complete)
        self.assertEqual(page.total_hint, 70)
        self.assertIn("IROP-37", {item.external_id for item in page.items})
        self.assertNotEqual(
            next(item for item in page.items if item.external_id == "IROP-37").metadata["listing_snapshot_id"],
            next(item for item in page.items if item.external_id == "IROP-120").metadata["listing_snapshot_id"],
        )
        self.assertTrue(any("page=8" in row["source_url"] for row in snapshots))

    async def test_calendar_keeps_each_item_listing_snapshot_provenance(self):
        first = listing_page(list(range(110, 100, -1)), more=True)
        first += '<a href="/media/calendar/irop.xlsx">Stáhnout kalendář [XLXS]</a>'
        second = listing_page([120, *range(100, 91, -1)])
        self.ajax_pages[2] = second
        self.ajax_pages[3] = second
        with patch(__name__ + ".LISTING", first), tempfile.TemporaryDirectory() as tmp:
            client, ctx = await self.context(tmp)
            try:
                page = await IropAdapter().discover(ctx, None)
            finally:
                await client.aclose()
            sources = {
                row["snapshot_id"]: row["source_url"]
                for path in Path(tmp).rglob("*.json")
                if (row := json.loads(path.read_text(encoding="utf-8"))).get("snapshot_id")
            }

        self.assertTrue(page.is_complete)
        self.assertEqual(page.total_hint, 21)
        i120 = next(item for item in page.items if item.external_id == "IROP-120")
        i122 = next(item for item in page.items if item.external_id == "IROP-122")
        self.assertEqual(sources[i120.metadata["listing_snapshot_id"]],
                         "https://irop.gov.cz/cs/systemove-stranky/ajax-pages/vyzvyajax2021new?count=10&page=2")
        self.assertEqual(sources[i120.metadata["calendar_snapshot_id"]],
                         "https://irop.gov.cz/media/calendar/irop.xlsx")
        self.assertNotIn("listing_snapshot_id", i122.metadata)
        self.assertEqual(sources[i122.metadata["calendar_snapshot_id"]],
                         "https://irop.gov.cz/media/calendar/irop.xlsx")

    async def test_paged_discovery_fails_closed_on_request_or_parse_failure(self):
        first = listing_page(list(range(120, 110, -1)), more=True)
        self.ajax_pages[2] = listing_page(list(range(110, 100, -1)))
        with patch(__name__ + ".LISTING", first), tempfile.TemporaryDirectory() as tmp:
            client, ctx = await self.context(tmp)
            try:
                self.ajax_fail_page = 3
                with self.assertRaisesRegex(RuntimeError, "page 3 returned HTTP 503"):
                    await IropAdapter().discover(ctx, None)
                self.ajax_fail_page = None
                self.ajax_pages[3] = "<html><body>Unexpected response</body></html>"
                with self.assertRaisesRegex(RuntimeError, "page 3 cannot be parsed"):
                    await IropAdapter().discover(ctx, None)
            finally:
                await client.aclose()

    async def test_paged_discovery_rejects_partial_overlap_and_missing_marker(self):
        first = listing_page(list(range(120, 110, -1)), more=True)
        self.ajax_pages[2] = listing_page([120, *range(110, 101, -1)])
        with patch(__name__ + ".LISTING", first), tempfile.TemporaryDirectory() as tmp:
            client, ctx = await self.context(tmp)
            try:
                with self.assertRaisesRegex(RuntimeError, "overlaps earlier pages"):
                    await IropAdapter().discover(ctx, None)
            finally:
                await client.aclose()
        with patch(__name__ + ".LISTING", listing_page(list(range(120, 110, -1)))):
            with tempfile.TemporaryDirectory() as tmp:
                client, ctx = await self.context(tmp)
                try:
                    with self.assertRaisesRegex(RuntimeError, "no usable pagination marker"):
                        await IropAdapter().discover(ctx, None)
                finally:
                    await client.aclose()

    async def test_nine_official_cards_without_more_marker_fail_closed(self):
        with patch(__name__ + ".LISTING", listing_page(list(range(120, 111, -1)))):
            with tempfile.TemporaryDirectory() as tmp:
                client, ctx = await self.context(tmp)
                try:
                    with self.assertRaisesRegex(RuntimeError, "no usable pagination marker"):
                        await IropAdapter().discover(ctx, None)
                finally:
                    await client.aclose()

    async def test_paged_discovery_rejects_first_page_repeat_and_page_cap(self):
        first = listing_page(list(range(120, 110, -1)), more=True)
        self.ajax_pages[2] = listing_page(list(range(120, 110, -1)))
        with patch(__name__ + ".LISTING", first), tempfile.TemporaryDirectory() as tmp:
            client, ctx = await self.context(tmp)
            try:
                with self.assertRaisesRegex(RuntimeError, "without progress"):
                    await IropAdapter().discover(ctx, None)
                self.ajax_pages[2] = listing_page(list(range(110, 100, -1)))
                with patch("dotacni_majak_irop.adapter._MAX_LISTING_PAGES", 2):
                    with self.assertRaisesRegex(RuntimeError, "exceeded bounded pagination"):
                        await IropAdapter().discover(ctx, None)
            finally:
                await client.aclose()

    async def test_detail_extracts_decision_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            client, ctx = await self.context(tmp)
            try:
                adapter = IropAdapter()
                page = await adapter.discover(ctx, None)
                item = next(i for i in page.items if i.external_id == "IROP-120")
                record = (await adapter.fetch_record(ctx, item)).record
            finally:
                await client.aclose()

        self.assertIsNotNone(record)
        self.assertEqual(record.native_status, "OPEN")
        grant = ProgrammeNormalizer(adapter).normalize(item, record, ctx.now)
        grant.validate()
        self.assertEqual(grant.submission_close_at, "2026-12-17")
        self.assertEqual(grant.raw_snapshot_id, record.snapshot_ids[0])
        self.assertEqual(grant.applicant_types_text, record.raw_fields["eligibleApplicantsText"])
        self.assertTrue(grant.document_links)
        for key in ["callNumber", "detailStatusText", "detailTitle"]:
            missing = record.model_copy(update={"raw_fields": {**record.raw_fields, key: None}})
            with self.assertRaises(ValueError):
                ProgrammeNormalizer(adapter).normalize(item, missing, ctx.now)

        self.assertEqual(record.raw_fields["callNumber"], "120")
        self.assertEqual(record.raw_fields["callType"], "Průběžná")
        self.assertIn("kraje; obce", record.raw_fields["eligibleApplicantsText"])
        self.assertEqual(record.raw_fields["allocationCzk"], 1_798_341_944)
        self.assertEqual(len(record.raw_fields["history"]), 1)
        self.assertIn(
            "kybernetické bezpečnosti",
            record.raw_fields["generalInfoText"],
        )
        self.assertEqual(
            {artifact.role for artifact in record.artifacts},
            {"CALL_DOCUMENT", "GUIDELINES", "ANNEX"},
        )

    async def test_bare_text_general_info_is_searchable_and_stops_at_next_heading(self):
        listing = LISTING.replace(
            '<a href="/media/calendar/irop.xlsx">',
            '<a href="/cs/vyzvy-2021-2027/vyzvy/37vyzvairop">'
            '37. výzva IROP - Základní školy - SC 4.1 (ITI) Otevřená</a>'
            '<a href="/media/calendar/irop.xlsx">',
        )
        with patch(__name__ + ".LISTING", listing), tempfile.TemporaryDirectory() as tmp:
            client, ctx = await self.context(tmp)
            try:
                adapter = IropAdapter()
                item = next(
                    i for i in (await adapter.discover(ctx, None)).items
                    if i.external_id == "IROP-37"
                )
                record = (await adapter.fetch_record(ctx, item)).record
                grant = ProgrammeNormalizer(adapter).normalize(item, record, ctx.now)
            finally:
                await client.aclose()

        self.assertIsNotNone(record)
        raw_text = record.raw_fields["generalInfoText"]
        for expected in ("odborných učeben", "nákup vybavení", "integrované územní strategii ITI"):
            self.assertIn(expected, raw_text)
            self.assertIn(expected, grant.summary)
            self.assertIn(expected, grant.supported_activities)
        self.assertNotIn("38. výzva", raw_text)
        self.assertNotIn("Nesouvisející aktualita", raw_text)
        self.assertIsNone(grant.applicant_types_text)
        self.assertEqual(
            grant.source_url,
            "https://irop.gov.cz/cs/vyzvy-2021-2027/vyzvy/37vyzvairop",
        )

    async def test_public_layout_applicants_and_media_handler_document(self):
        html = DETAIL.replace(
            "<tr><td>Oprávnění žadatelé:</td><td>kraje; obce; organizace zřizované nebo zakládané kraji / obcemi</td></tr>",
            "",
        ).replace("</table>", '</table><div>Oprávnění žadatelé: <span>kraje a obce</span></div>', 1)
        html = html.replace("/media/files/120-text-vyzvy.pdf", "/getmedia/call-id/text.pdf.aspx?ext=.pdf")
        with patch(__name__ + ".DETAIL", html), tempfile.TemporaryDirectory() as tmp:
            client, ctx = await self.context(tmp)
            try:
                adapter = IropAdapter()
                item = next(i for i in (await adapter.discover(ctx, None)).items if i.external_id == "IROP-120")
                record = (await adapter.fetch_record(ctx, item)).record
                grant = ProgrammeNormalizer(adapter).normalize(item, record, ctx.now)
            finally:
                await client.aclose()
        self.assertEqual(grant.applicant_types_text, "kraje a obce")
        self.assertTrue(any(url.endswith("text.pdf.aspx?ext=.pdf") for _, url in grant.document_links))

    async def test_call_document_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            client, ctx = await self.context(tmp)
            try:
                adapter = IropAdapter()
                page = await adapter.discover(ctx, None)
                item = next(i for i in page.items if i.external_id == "IROP-120")
                record = (await adapter.fetch_record(ctx, item)).record
                artifact = next(
                    a for a in record.artifacts if a.role == "CALL_DOCUMENT"
                )
                result = await adapter.fetch_artifact(ctx, artifact)
            finally:
                await client.aclose()

        self.assertTrue(result.snapshot_id)
        self.assertGreater(result.size_bytes or 0, 0)


if __name__ == "__main__":
    unittest.main()
