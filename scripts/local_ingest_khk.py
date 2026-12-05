from __future__ import annotations

import argparse
import asyncio
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "connectors" / "khk" / "src"))
sys.path.insert(0, str(ROOT / "pipelines" / "ingestion" / "src"))

from dotacni_majak_ingestion.collection import collect_searchable_grants
from dotacni_majak_ingestion.khk_normalizer import KhkGrantNormalizer
from dotacni_majak_khk import KhkAdapter
from local_trusted_publish import observe_collection, publish_grants_to_local_d1


_NORMALIZER = KhkGrantNormalizer()
_SELECT_EXCLUDED = {"CLOSED", "CANCELLED", "ARCHIVED"}


def to_searchable(item, record, captured_at: datetime):
    return _NORMALIZER.normalize(item, record, captured_at)


async def collect(limit: int | None, raw_dir: Path):
    result = await collect_searchable_grants(
        adapter=KhkAdapter(),
        normalizer=_NORMALIZER,
        raw_dir=raw_dir,
        limit=limit,
        timeout_seconds=30,
        max_response_bytes=25 * 1024 * 1024,
    )
    return list(result.grants), list(result.failures), result.discovered


async def async_main(args: argparse.Namespace) -> None:
    raw_dir = Path(args.raw_dir).resolve()
    with observe_collection(args.db_root, KhkAdapter.descriptor):
        grants, failures, discovered = await collect(args.limit, raw_dir)
    summary = publish_grants_to_local_d1(
        grants,
        raw_dir=raw_dir,
        persist_root=Path(args.db_root).resolve(),
        adapter_version=KhkAdapter.descriptor.adapter_version,
        now=datetime.now(timezone.utc),
        discovered_count=discovered,
        collection_error_count=len(failures),
        coverage_scope="PUBLIC_LISTING",
        coverage_limit=len(grants),
    )

    print(f"DB={summary.database_path}")
    print(f"GRANTS={summary.grants}")
    print(f"SEARCH_EVENTS={summary.search_events_delivered}")
    print(f"FAILURES={len(failures)}")
    print(f"DISCOVERED={discovered}")
    if grants:
        live = [g for g in grants if g.status not in _SELECT_EXCLUDED]
        for grant in (live[:5] or grants[:5]):
            print(f"SELECTED={grant.source_external_id} | {grant.status} | {grant.title}")
    for failure in failures:
        print(f"WARNING={failure}", file=sys.stderr)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Fetch current KHK calls and publish through the trusted local D1 pipeline."
    )
    parser.add_argument(
        "--db-root",
        default=str(ROOT / ".wrangler" / "local"),
        help="Wrangler --persist-to root containing the migrated local D1 database.",
    )
    parser.add_argument("--raw-dir", default=str(ROOT / ".local" / "raw"))
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help=(
            "Maximum records for an explicit test/verification run. "
            "Omit for the full official scope (all current/prior/next KHK cycles)."
        ),
    )
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be >= 1 when supplied")
    asyncio.run(async_main(args))


if __name__ == "__main__":
    main()