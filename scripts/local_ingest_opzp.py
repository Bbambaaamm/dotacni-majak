"""Publish records from the public OPŽP listing through the trusted local pipeline."""
from __future__ import annotations

import argparse
import asyncio
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "connectors" / "opzp" / "src"))
sys.path.insert(0, str(ROOT / "pipelines" / "ingestion" / "src"))

from dotacni_majak_ingestion.collection import collect_searchable_grants
from dotacni_majak_ingestion.local_publish import SearchableGrant, slugify, stable_id
from dotacni_majak_ingestion.normalization import source_document_links
from dotacni_majak_opzp import OpzpAdapter
from dotacni_majak_source_sdk import DiscoveryItem, NativeRecord
from local_trusted_publish import observe_collection, publish_grants_to_local_d1


# Only publisher-declared labels may enter the public catalogue. The
# adapter also estimates a status from dates for its diagnostic consumers.
DECLARED_STATUSES = {
    "příjem žádostí probíhá": "OPEN",
    "příjem žádostí bude zahájen": "PLANNED",
    "příjem žádostí byl ukončen": "CLOSED",
    "příjem žádostí ukončen": "CLOSED",
    "příjem žádostí pozastaven": "PAUSED",
    "výzva zrušena": "CANCELLED",
}


class OpzpGrantNormalizer:
    def normalize(
        self, item: DiscoveryItem, record: NativeRecord, captured_at: datetime
    ) -> SearchableGrant:
        source = OpzpAdapter.descriptor
        if record.source_code != source.code or record.external_id != item.external_id:
            raise ValueError("OPŽP detail identity differs from discovery")
        if str(record.detail_url) != str(item.detail_url) or len(record.snapshot_ids) != 1:
            raise ValueError("OPŽP requires one RAW snapshot for the discovered detail")
        fields = record.raw_fields
        status_text = str(fields.get("officialStatusText") or "").strip().casefold()
        status = DECLARED_STATUSES.get(status_text)
        if status is None:
            raise ValueError("OPŽP detail has no recognized declared status")
        snapshot = record.snapshot_ids[0]
        digest = snapshot.rsplit(":", 1)[-1]
        grant_id = stable_id("grant", "opzp", record.external_id)
        title = fields.get("detailTitle")
        if not title:
            raise ValueError("OPŽP detail lacks a source title")
        purpose = fields.get("purposeText") or ""
        applicants = ", ".join(fields.get("applicants") or [])
        return SearchableGrant(
            source_id="source:opzp",
            source_code=source.code,
            source_name=source.name,
            source_base_url=str(source.base_url),
            adapter_key="opzp-cz",
            source_external_id=record.external_id,
            source_url=str(record.detail_url),
            content_hash=digest,
            raw_snapshot_id=snapshot,
            provider_id="provider:opzp:unspecified",
            provider_name="Poskytovatel z detailu OPŽP neověřen",
            provider_type="NATIONAL",
            programme_id="programme:opzp:2021-2027",
            programme_name=source.name,
            funding_origin="EU_SHARED",
            grant_call_id=grant_id,
            grant_version_id=stable_id(grant_id, "sha", digest[:24]),
            canonical_slug=slugify(record.external_id),
            title=title,
            summary=purpose,
            applicant_types_text=applicants or None,
            document_links=source_document_links(record, source.allowed_hosts),
            supported_activities=purpose,
            status=status,
            verification_status="AUTO_EXTRACTED",
            captured_at=captured_at.isoformat(),
            submission_open_at=fields.get("submissionOpenAt"),
            submission_close_at=fields.get("submissionCloseAt"),
            currency_code="CZK" if fields.get("allocationCzk") is not None else None,
        )


async def ingest(args: argparse.Namespace) -> None:
    with observe_collection(args.db_root, OpzpAdapter.descriptor):
        result = await collect_searchable_grants(
            adapter=OpzpAdapter(), normalizer=OpzpGrantNormalizer(), raw_dir=args.raw_dir,
            limit=args.limit,
        )
    summary = publish_grants_to_local_d1(
        result.grants, raw_dir=args.raw_dir, persist_root=args.db_root,
        adapter_version=OpzpAdapter.descriptor.adapter_version,
        coverage_scope="PUBLIC_LISTING",
        coverage_limit=args.limit,
        discovered_count=result.discovered, collection_error_count=len(result.failures),
    )
    print(f"GRANTS={summary.grants} SEARCH_EVENTS={summary.search_events_delivered} FAILURES={len(result.failures)}")
    for failure in result.failures:
        print(f"WARNING={failure}", file=sys.stderr)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db-root", type=Path, default=ROOT / ".wrangler" / "local")
    parser.add_argument("--raw-dir", type=Path, default=ROOT / ".local" / "raw")
    parser.add_argument("--limit", type=int)
    asyncio.run(ingest(parser.parse_args()))
