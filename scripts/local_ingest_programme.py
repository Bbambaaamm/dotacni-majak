"""Publish public IROP and OP TAK call details through the local trusted pipeline."""
from __future__ import annotations

import argparse
import asyncio
import re
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
for package in ["connectors/irop", "connectors/optak", "pipelines/ingestion"]:
    sys.path.insert(0, str(ROOT / package / "src"))

from dotacni_majak_ingestion.collection import collect_searchable_grants
from dotacni_majak_ingestion.local_publish import SearchableGrant, slugify, stable_id
from dotacni_majak_ingestion.normalization import source_document_links
from dotacni_majak_irop import IropAdapter
from dotacni_majak_optak import OpTakAdapter
from dotacni_majak_source_sdk import AdapterContext, DiscoveryItem, NativeRecord, SourceCheckpoint
from local_trusted_publish import observe_collection, publish_grants_to_local_d1


class LocalOpTakAdapter(OpTakAdapter):
    async def discover(self, ctx: AdapterContext, checkpoint: SourceCheckpoint | None):
        page = await super().discover(ctx, checkpoint)
        # Prioritization is only for the local sample, never for final status.
        items = sorted(page.items, key=lambda i: (i.native_status_hint != "OPEN", i.external_id))
        return page.model_copy(update={"items": items})


class ProgrammeNormalizer:
    def __init__(self, adapter: IropAdapter | OpTakAdapter):
        self.source = adapter.descriptor

    def normalize(self, item: DiscoveryItem, record: NativeRecord, captured_at: datetime):
        source = self.source
        fields = record.raw_fields
        if record.source_code != source.code or record.external_id != item.external_id:
            raise ValueError("record identity differs from discovery")
        if str(record.detail_url) != str(item.detail_url) or len(record.snapshot_ids) != 1:
            raise ValueError("one detail snapshot is required")
        title = fields.get("detailTitle")
        if not title:
            raise ValueError("missing title in official detail")
        if source.code == "IROP":
            number = fields.get("callNumber")
            if not number or record.external_id != f"IROP-{int(number)}":
                raise ValueError("IROP detail number differs from discovery")
            status = {
                "otevřená": "OPEN", "uzavřená": "CLOSED", "ukončená": "CLOSED",
                "plánovaná": "PLANNED", "zrušená": "CANCELLED", "pozastavená": "PAUSED",
            }.get(str(fields.get("detailStatusText") or "").strip().casefold())
            provider = "Ministerstvo pro místní rozvoj ČR"
            provider_id = "provider:irop:mmr"
            summary = fields.get("generalInfoText") or ""
            # A common announcement can describe several different calls.
            numbers = set(re.findall(r"(\d+)\.\s*výzv", summary, re.I))
            if numbers - {str(number)}:
                summary = ""
        else:
            path = urlsplit(str(record.detail_url)).path
            if not re.fullmatch(r"/(?:cs/)?podporovane-aktivity-optak/[^/]+/[^/]+/?", path):
                raise ValueError("not a supported OP TAK programme-call detail")
            status = fields.get("detailStatus")
            provider = "Poskytovatel z detailu OP TAK neověřen"
            provider_id = "provider:optak:unspecified"
            summary = fields.get("supportedActivitiesText") or ""
        if status not in {"OPEN", "PLANNED", "CLOSED", "CANCELLED", "PAUSED"}:
            raise ValueError("call detail does not declare a recognized status")
        key = source.code.lower()
        call_id = stable_id("grant", key, record.external_id)
        snapshot = record.snapshot_ids[0]
        digest = snapshot.rsplit(":", 1)[-1]
        currency = "CZK" if fields.get("allocationCzk") is not None or "Kč" in (fields.get("projectAmountText") or "") else None
        return SearchableGrant(
            source_id=f"source:{key}",
            source_code=source.code,
            source_name=source.name,
            source_base_url=str(source.base_url),
            adapter_key=f"{key}-cz",
            source_external_id=record.external_id,
            source_url=str(record.detail_url),
            content_hash=digest,
            raw_snapshot_id=snapshot,
            provider_id=provider_id,
            provider_name=provider,
            provider_type="NATIONAL",
            programme_id=f"programme:{key}:2021-2027",
            programme_name=fields["programme"],
            funding_origin="EU_SHARED",
            grant_call_id=call_id,
            grant_version_id=stable_id(call_id, "sha", digest[:24]),
            canonical_slug=slugify(record.external_id),
            title=title,
            summary=summary[:4000],
            supported_activities=summary[:4000],
            eligible_costs=(fields.get("eligibleCostsText") or "")[:4000],
            applicant_types_text=fields.get("eligibleApplicantsText") or None,
            document_links=source_document_links(record, source.allowed_hosts),
            status=status,
            verification_status="AUTO_EXTRACTED",
            captured_at=captured_at.isoformat(),
            submission_open_at=fields.get("detailOpenAt"),
            submission_close_at=fields.get("detailCloseAt"),
            currency_code=currency,
        )


async def ingest(args: argparse.Namespace):
    adapter = IropAdapter() if args.source == "IROP" else LocalOpTakAdapter()
    with observe_collection(args.db_root, adapter.descriptor):
        result = await collect_searchable_grants(
            adapter=adapter,
            normalizer=ProgrammeNormalizer(adapter),
            raw_dir=args.raw_dir,
            limit=args.limit,
        )
    summary = publish_grants_to_local_d1(
        result.grants,
        raw_dir=args.raw_dir,
        persist_root=args.db_root,
        adapter_version=adapter.descriptor.adapter_version,
        coverage_scope="PUBLIC_LISTING",
        coverage_limit=args.limit,
        discovered_count=result.discovered,
        collection_error_count=len(result.failures),
    )
    print(f"GRANTS={summary.grants} SEARCH_EVENTS={summary.search_events_delivered} FAILURES={len(result.failures)}")
    for failure in result.failures:
        print(f"WARNING={failure}", file=sys.stderr)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", choices=("IROP", "OPTAK"))
    parser.add_argument("--db-root", type=Path, default=ROOT / ".wrangler" / "local")
    parser.add_argument("--raw-dir", type=Path, default=ROOT / ".local" / "raw")
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be positive")
    asyncio.run(ingest(args))
