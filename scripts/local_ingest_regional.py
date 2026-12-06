"""Ingest one regional connector into the local trusted D1 catalog.

Usage:
    python scripts/local_ingest_regional.py JHC --limit 5

The adapter performs the official discovery/detail retrieval and RAW
snapshotting.  This script only adapts the result to the shared grant model,
publishes one atomic source run, and delivers the search projection event.
A failed fetch never publishes a replacement for the previous good data.
"""
from __future__ import annotations

import argparse
import asyncio
import importlib
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for _connector_src in sorted((ROOT / "connectors").glob("*/src")):
    sys.path.insert(0, str(_connector_src))
sys.path.insert(0, str(ROOT / "pipelines" / "ingestion" / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from dotacni_majak_ingestion.collection import collect_searchable_grants
from dotacni_majak_ingestion.regional_normalizer import RegionalNormalizer
from dotacni_majak_ingestion.regional_sources import (
    REGIONAL_SOURCES,
    RegionalSource,
    get_regional_source,
)
from local_trusted_publish import observe_collection, publish_grants_to_local_d1


def _adapter(source: RegionalSource):
    module = importlib.import_module(source.adapter_module)
    adapter_class = getattr(module, source.adapter_class)
    return adapter_class()


async def ingest(args: argparse.Namespace) -> None:
    source = get_regional_source(args.source)
    adapter = _adapter(source)
    normalizer = RegionalNormalizer(
        mapping=source.mapping,
        allowed_hosts=tuple(adapter.descriptor.allowed_hosts),
    )

    with observe_collection(args.db_root, adapter.descriptor):
        result = await collect_searchable_grants(
            adapter=adapter,
            normalizer=normalizer,
            raw_dir=args.raw_dir,
            limit=args.limit,
            timeout_seconds=30,
            max_response_bytes=25 * 1024 * 1024,
        )

    coverage_limit = (
        result.discovery_total
        if result.discovery_total is not None
        else result.discovered
    )
    summary = publish_grants_to_local_d1(
        result.grants,
        raw_dir=args.raw_dir,
        persist_root=args.db_root,
        adapter_version=adapter.descriptor.adapter_version,
        now=datetime.now(timezone.utc),
        discovered_count=result.discovered,
        discovery_total=result.discovery_total,
        collection_error_count=len(result.failures),
        coverage_scope="PUBLIC_LISTING",
        coverage_limit=coverage_limit,
    )

    print(f"SOURCE={source.code}")
    print(f"REGION={source.mapping.region_code}")
    print(f"REGION_NAME={source.mapping.region_name}")
    print(f"DB={summary.database_path}")
    print(f"GRANTS={summary.grants}")
    print(f"SEARCH_EVENTS={summary.search_events_delivered}")
    print(f"FAILURES={len(result.failures)}")
    print(f"DISCOVERED={result.discovered}")
    print(
        "DISCOVERY_TOTAL="
        f"{result.discovery_total if result.discovery_total is not None else result.discovered}"
    )
    for grant in result.grants[:5]:
        print(
            f"SELECTED={grant.source_external_id} | {grant.status} | "
            f"{grant.title} | {grant.region_code if hasattr(grant, 'region_code') else source.mapping.region_code}"
        )
    for failure in result.failures:
        print(f"WARNING={failure}", file=sys.stderr)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "source",
        choices=sorted(REGIONAL_SOURCES),
        help="regional source code (for example JHC, LBK, KVK, PLK)",
    )
    parser.add_argument(
        "--db-root",
        type=Path,
        default=ROOT / ".wrangler" / "local",
        help="Wrangler --persist-to root containing the migrated local D1 database",
    )
    parser.add_argument(
        "--raw-dir",
        type=Path,
        default=ROOT / ".local" / "raw",
        help="RAW snapshot directory",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="explicit test/verification cap; omit for the full official listing",
    )
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be >= 1 when supplied")
    asyncio.run(ingest(args))


if __name__ == "__main__":
    main()