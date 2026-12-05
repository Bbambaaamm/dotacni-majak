import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "connectors" / "plzensky" / "src"))
sys.path.insert(0, str(ROOT / "pipelines" / "ingestion" / "src"))

from dotacni_majak_ingestion.normalization import PlzenskyGrantNormalizer
from dotacni_majak_ingestion.snapshot import LocalRawSnapshotStore
from dotacni_majak_plzensky import PlzenskyAdapter
from dotacni_majak_source_sdk import AdapterContext, GuardedHttpClient

INDEX = (ROOT / "connectors" / "plzensky" / "fixtures" / "index.html").read_text(encoding="utf-8")
DETAIL = (ROOT / "connectors" / "plzensky" / "fixtures" / "detail.html").read_text(encoding="utf-8")
DETAIL_P_STRONG = (ROOT / "connectors" / "plzensky" / "fixtures" / "detail_p_strong.html").read_text(encoding="utf-8")
GRID_OPEN = (ROOT / "connectors" / "plzensky" / "fixtures" / "grid-open.json").read_text(encoding="utf-8")
GRID_PLANNED = (ROOT / "connectors" / "plzensky" / "fixtures" / "grid-planned.json").read_text(encoding="utf-8")


async def public_resolver(host: str, port: int) -> list[str]:
    return ["93.184.216.34"]


async def no_sleep(_: float) -> None:
    return None


class PlzenskyNormalizationTest(unittest.IsolatedAsyncioTestCase):
    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.rstrip("/")
        if path == "/verejnost":
            grid = request.url.params.get("_name")
            if grid == "DotacniTitulyOtevrene":
                return httpx.Response(200, text=GRID_OPEN, headers={"content-type": "application/json"}, request=request)
            if grid == "DotacniTitulyPripravovane":
                return httpx.Response(200, text=GRID_PLANNED, headers={"content-type": "application/json"}, request=request)
            return httpx.Response(200, text=INDEX, headers={"content-type": "text/html"}, request=request)
        if path in {"/verejnost/dotacnititul/1589", "/verejnost/dotacnititul/1605"}:
            return httpx.Response(200, text=DETAIL, headers={"content-type": "text/html; charset=utf-8"}, request=request)
        if "/soubor/" in path:
            return httpx.Response(200, content=b"%PDF-fixture", headers={"content-type": "application/pdf"}, request=request)
        return httpx.Response(404, request=request)

    async def test_normalizes_open_plzensky_call(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapter = PlzenskyAdapter()
            client = GuardedHttpClient(
                allowed_hosts=set(adapter.descriptor.allowed_hosts),
                resolver=public_resolver,
                sleeper=no_sleep,
                transport=httpx.MockTransport(self.handler),
            )
            try:
                ctx = AdapterContext(
                    run_id="plzensky-normalization-test",
                    http=client,
                    logger=None,
                    budget=None,
                    snapshots=LocalRawSnapshotStore(tmp),
                    now=datetime(2026, 9, 23, 12, 0, tzinfo=timezone.utc),
                )
                page = await adapter.discover(ctx, None)
                item = next(x for x in page.items if x.external_id == "PLK-1589")
                result = await adapter.fetch_record(ctx, item)
                grant = PlzenskyGrantNormalizer().normalize(item, result.record, ctx.now)
            finally:
                await client.aclose()

        self.assertEqual(grant.title, "Obědy do škol v Plzeňském kraji 2026/2027")
        self.assertEqual(grant.status, "OPEN")
        self.assertEqual(grant.provider_id, "provider:plzensky")
        self.assertEqual(grant.provider_type, "REGIONAL")
        self.assertEqual(grant.funding_origin, "CZ_REGION")
        self.assertNotEqual(grant.programme_id, "")
        self.assertIn("škol", grant.programme_name)
        self.assertIn("školního stravování", grant.summary)
        self.assertIn("12 745 105 Kč", grant.eligible_costs)
        self.assertIn("Obědy do škol", grant.keywords)
        self.assertNotIn("Odbor", grant.keywords)
        self.assertTrue(grant.content_hash == grant.content_hash.lower())
        self.assertEqual(len(grant.content_hash), 64)
        self.assertEqual(grant.source_code, "PLK")
        self.assertEqual(grant.grant_call_id, "grant:plzensky:PLK-1589")

    async def test_normalizes_p_strong_sections(self):
        def strong_handler(request: httpx.Request) -> httpx.Response:
            path = request.url.path.rstrip("/")
            if path == "/verejnost":
                grid = request.url.params.get("_name")
                if grid == "DotacniTitulyOtevrene":
                    return httpx.Response(200, text=GRID_OPEN, headers={"content-type": "application/json"}, request=request)
                if grid == "DotacniTitulyPripravovane":
                    return httpx.Response(200, text=GRID_PLANNED, headers={"content-type": "application/json"}, request=request)
                return httpx.Response(200, text=INDEX, headers={"content-type": "text/html"}, request=request)
            if path in {"/verejnost/dotacnititul/1589", "/verejnost/dotacnititul/1605"}:
                return httpx.Response(200, text=DETAIL_P_STRONG, headers={"content-type": "text/html; charset=utf-8"}, request=request)
            if "/soubor/" in path:
                return httpx.Response(200, content=b"%PDF-fixture", headers={"content-type": "application/pdf"}, request=request)
            return httpx.Response(404, request=request)

        with tempfile.TemporaryDirectory() as tmp:
            adapter = PlzenskyAdapter()
            client = GuardedHttpClient(
                allowed_hosts=set(adapter.descriptor.allowed_hosts),
                resolver=public_resolver,
                sleeper=no_sleep,
                transport=httpx.MockTransport(strong_handler),
            )
            try:
                ctx = AdapterContext(
                    run_id="plzensky-p-strong-test",
                    http=client,
                    logger=None,
                    budget=None,
                    snapshots=LocalRawSnapshotStore(tmp),
                    now=datetime(2026, 9, 23, 12, 0, tzinfo=timezone.utc),
                )
                page = await adapter.discover(ctx, None)
                item = next(x for x in page.items if x.external_id == "PLK-1589")
                result = await adapter.fetch_record(ctx, item)
                grant = PlzenskyGrantNormalizer().normalize(item, result.record, ctx.now)
            finally:
                await client.aclose()

        self.assertTrue(grant.supported_activities)
        self.assertIn("Podpora školního stravování", grant.supported_activities)
        self.assertIn("Zajištění přístupu dětí", grant.supported_activities)
        self.assertIn("Školy a školská zařízení", grant.supported_activities)
        self.assertIn("školního stravování", grant.summary)
        self.assertIn("12 745 105 Kč", grant.eligible_costs)


if __name__ == "__main__":
    unittest.main()