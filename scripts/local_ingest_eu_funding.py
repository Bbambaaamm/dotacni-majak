from __future__ import annotations

import argparse
import asyncio
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "connectors" / "eu-funding" / "src"))
sys.path.insert(0, str(ROOT / "pipelines" / "ingestion" / "src"))

from dotacni_majak_eu_funding import EuFundingTendersAdapter
from dotacni_majak_ingestion.collection import collect_searchable_grants
from dotacni_majak_ingestion.normalization import EuFundingGrantNormalizer
from local_trusted_publish import observe_collection, publish_grants_to_local_d1


_NORMALIZER = EuFundingGrantNormalizer()


async def collect(*, limit: int | None, raw_dir: Path):
    result = await collect_searchable_grants(
        adapter=EuFundingTendersAdapter(page_size=100),
        normalizer=_NORMALIZER,
        raw_dir=raw_dir,
        limit=limit,
        timeout_seconds=60,
        max_response_bytes=30 * 1024 * 1024,
    )
    return list(result.grants), list(result.failures), result.pages, result.discovered


async def async_main(args: argparse.Namespace) -> None:
    raw_dir = Path(args.raw_dir).resolve()
    with observe_collection(args.db_root, EuFundingTendersAdapter.descriptor):
        grants, failures, pages, discovered = await collect(limit=args.limit, raw_dir=raw_dir)
    summary = publish_grants_to_local_d1(
        grants,
        raw_dir=raw_dir,
        persist_root=Path(args.db_root).resolve(),
        adapter_version=EuFundingTendersAdapter.descriptor.adapter_version,
        now=datetime.now(timezone.utc),
        discovered_count=discovered,
        collection_error_count=len(failures),
        coverage_scope="SOURCE_QUERY",
        coverage_limit=args.limit,
    )

    print(f"DB={summary.database_path}")
    print(f"GRANTS={summary.grants}")
    print(f"SEARCH_EVENTS={summary.search_events_delivered}")
    print(f"PAGES={pages}")
    print(f"FAILURES={len(failures)}")
    for failure in failures:
        print(f"WARNING={failure}", file=sys.stderr)


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Fetch current EU Funding & Tenders opportunities and publish "
            "through the trusted local D1 pipeline."
        )
    )
    parser.add_argument(
        "--db-root",
        default=str(ROOT / ".wrangler" / "local"),
        help="Wrangler --persist-to root containing the migrated local D1 database.",
    )
    parser.add_argument(
        "--raw-dir",
        default=str(ROOT / ".local" / "raw"),
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help=(
            "Optional development cap on normalized opportunities. "
            "Default: all discovered active/planned records."
        ),
    )
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be >= 1")
    asyncio.run(async_main(args))


if __name__ == "__main__":
    main()
