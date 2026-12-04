from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path


_REQUIRED_TABLES = {"grant_calls", "grant_call_versions", "source_registry", "source_runs"}


def find_local_d1_database(persist_root: str | Path) -> Path:
    root = Path(persist_root).resolve()
    if not root.exists():
        raise FileNotFoundError(f"Wrangler persistence does not exist: {root}")

    matches: list[Path] = []
    for path in root.rglob("*.sqlite"):
        if path.name == "metadata.sqlite":
            continue
        try:
            connection = sqlite3.connect(
                f"file:{path.as_posix()}?mode=ro", uri=True, timeout=2
            )
            try:
                tables = {
                    str(row[0])
                    for row in connection.execute(
                        "SELECT name FROM sqlite_master WHERE type='table'"
                    )
                }
            finally:
                connection.close()
        except sqlite3.Error:
            continue
        if _REQUIRED_TABLES.issubset(tables):
            matches.append(path.resolve())

    if not matches:
        raise RuntimeError(
            "No migrated local D1 database found; run the D1 migrations first."
        )
    if len(matches) > 1:
        raise RuntimeError(
            "Multiple migrated local D1 databases found; refusing to guess: "
            + ", ".join(str(path) for path in sorted(matches))
        )
    return matches[0]


def apply_import(database: str | Path, sql_path: str | Path) -> tuple[int, int, str]:
    sql = Path(sql_path).read_text(encoding="utf-8")
    connection = sqlite3.connect(database, timeout=30)
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 30000")
    try:
        connection.executescript(sql)
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()

    connection = sqlite3.connect(database, timeout=30)
    try:
        run = connection.execute(
            """
            SELECT source_id, records_seen, status
            FROM source_runs
            ORDER BY started_at DESC, rowid DESC
            LIMIT 1
            """
        ).fetchone()
        calls = connection.execute(
            "SELECT COUNT(*) FROM grant_calls WHERE id LIKE 'grant:%'"
        ).fetchone()[0]
    finally:
        connection.close()
    if run is None:
        raise RuntimeError("import completed but no source_run was recorded")
    source_id, records_seen, status = str(run[0]), int(run[1]), str(run[2])
    return calls, records_seen, f"{source_id} {status}"


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Apply a local source-run SQL import to the local D1 SQLite file in one transaction."
    )
    parser.add_argument("--sql", required=True, help="SQL file produced by an ingestion script")
    parser.add_argument(
        "--persist-to",
        default=".wrangler/local",
        help="Wrangler local persistence root (default: .wrangler/local)",
    )
    parser.add_argument(
        "--database",
        help="Explicit D1 SQLite path; skips auto-discovery (useful in tests)",
    )
    args = parser.parse_args()

    database = Path(args.database) if args.database else find_local_d1_database(args.persist_to)
    calls, records_seen, run = apply_import(database, args.sql)
    print(f"DATABASE={database}")
    print(f"GRANT_CALLS={calls}")
    print(f"LAST_RUN={run}")
    print(f"RECORDS={records_seen}")


if __name__ == "__main__":
    main()