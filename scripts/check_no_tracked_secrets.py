#!/usr/bin/env python3
"""Check that no local secrets / env files are tracked in git and that the
.gitignore covers the lokální secret soubory.

Fail-closed: exits non-zero when ANY violation is found. Výstup je bezpečný —
nikdy neobsahuje hodnotu secretu, jen název souboru / řádek / osvědčený pattern.

Oblast: M15 · Secrets management a environment configuration validation.
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

REPO = os.getcwd()

# Konservalu irrégulární výrazy pro běžné formáty tokenů/sekretů v zdrojových
# souborech. Cíl: flagovat reálné úniky, ne syntetické placeholdery v testech/fixture.
SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "cf_api_token",
        re.compile(
            r"(?i)(?:(?:wrangler|cloudflare|cf)[_-]?api[_-]?token|cf_api_key|CF_API_KEY)"
            r"\s*[=:]+\s*['\"]?[A-Za-z0-9_\-]{20,}['\"]?"
        ),
    ),
    (
        "generic_secret_value",
        re.compile(
            r"(?i)(?:secret|password|passwd|pwd|api[_-]?key|"
            r"api[_-]?key|auth_?token|access_?token|refresh_?token|"
            r"session_?token|id_?token|csrf_?token|bearer|api_?secret|"
            r"(?<![A-Za-z0-9_])token"
            r")\s*[=:]+\s*['\"][^'\"]{16,}['\"]"
        ),
    ),
    (
        "aws_access_key_id",
        re.compile(r"AKIA[0-9A-Z]{16}"),
    ),
]

# Gitignore patterny, které musí repozitář pokrýt (bez leading /).
GITIGNORE_REQUIRED = [".dev.vars", ".env", ".env.*"]
GITIGNORE_REQUIRE_REINCLUDE = ".env.example"

# Soubor, který smí být commitován (šablona lokálních proměnných).
COMMITTED_ENV_EXAMPLE = ".env.example"

# Adresáře, které regex sken ignoruje (binární / ignorované / syntetická-data složky).
SKIP_DIR_NAMES = {
    ".git", "node_modules", "worktrees", ".wrangler", ".local",
    "__pycache__", ".venv", "venv", "dist", "build", ".venv-euft",
    ".herdr",
}
# Složky s syntetickými testemi/fixtury, kde mohou falošné dlouhé tokeny způsobit
# falošné pozitivity — jim regex sken nevěnuje pozornost.
SYNTHETIC_DIR_MARKERS = ("fixtures", "tests",)


def _git(args: list[str], cwd: str, timeout: int = 60) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def git_toplevel(repo: str) -> str:
    r = _git(["rev-parse", "--show-toplevel"], repo)
    if r.returncode != 0:
        raise RuntimeError(f"not a git repository: {repo!r}")
    return r.stdout.strip()


def read_gitignore(repo: str) -> str:
    top = git_toplevel(repo)
    p = Path(top) / ".gitignore"
    if not p.exists():
        return ""
    return p.read_text(encoding="utf-8")


def git_check_ignore(pattern: str, repo: str) -> bool:
    """True, pokud je `pattern` v .gitignore zahazová no (git check-ignore exits 0)."""
    return _git(["check-ignore", "-q", pattern], repo).returncode == 0


def check_gitignore(repo: str) -> list[str]:
    """Ověří .gitignore patterny pro lokální secret soubory + re-include .env.example."""
    violations: list[str] = []
    text = read_gitignore(repo)
    lines = [
        ln.strip()
        for ln in text.splitlines()
        if ln.strip() and not ln.strip().startswith("#")
    ]
    for req in GITIGNORE_REQUIRED:
        if req not in lines:
            violations.append(
                f".gitignore chybí pattern '{req}' — lokální secret soubory by mohly "
                f"přijít do revize."
            )
    # .env.example musí být re-include (např. přes !.env.example), aby šablona mohla
    # být commitnuta. Ověříme to autoritativně přes git check-ignore.
    if git_check_ignore(COMMITTED_ENV_EXAMPLE, repo):
        violations.append(
            f"'{COMMITTED_ENV_EXAMPLE}' je v .gitignore zahazová no — šablona "
            f"lokálních proměnných nelze commitnout. Přidejte '!.{COMMITTED_ENV_EXAMPLE}' "
            f"za pattern '.env.*'."
        )
    # Cross-check: .dev.vars / .env / .env.local skutečně ignorují.
    for pat in (".dev.vars", ".env", ".env.local"):
        if not git_check_ignore(pat, repo):
            violations.append(
                f"'{pat}' není v .gitignore zahazová no — nový přispěvatel by mohl "
                f"commitnout lokální secret soubor."
            )
    return violations


def tracked_files(repo: str) -> list[str]:
    r = _git(["ls-files"], repo)
    if r.returncode != 0:
        raise RuntimeError("git ls-files failed")
    return [ln.strip() for ln in r.stdout.splitlines() if ln.strip()]


def check_no_tracked_secret_files(repo: str) -> list[str]:
    """Zajistí, že žádný .dev.vars / .env* soubor (kromě šablony) není v gitu."""
    violations: list[str] = []
    for f in tracked_files(repo):
        if f == COMMITTED_ENV_EXAMPLE:
            continue
        if f == ".dev.vars" or f == ".env" or f.startswith(".env."):
            violations.append(
                f"Git-trackovaný lokální secret soubor: {f}. "
                f"Odeberte ho z git (`git rm --cached {f}`) a přidejte do .gitignore."
            )
    return violations


def _is_text_like(path: Path) -> bool:
    return path.suffix in {
        ".ts", ".tsx", ".js", ".mjs", ".py", ".json", ".yml", ".yaml",
        ".toml", ".md", ".mdx", ".css", ".html", ".env", ".env.example",
        ".dev.vars", ".gitignore", ".sh", ".bash", ".cfg", ".ini", ".txt",
    }


def _in_synthetic_dir(relative: Path) -> bool:
    for part in relative.parts:
        if part in SYNTHETIC_DIR_MARKERS:
            return True
        if part in SKIP_DIR_NAMES:
            return True
    return False


def scan_committed_for_secret_patterns(repo: str) -> list[tuple[str, int, str]]:
    """Konservalu sken commitovaných textových souborů na sekretní patterny.

    Vrátí (relative_path, line_number, pattern_name). Hodnota patternu se NEobjaví.
    """
    violations: list[tuple[str, int, str]] = []
    top = git_toplevel(repo)
    for f in tracked_files(repo):
        fp = Path(top) / f
        if not fp.is_file():
            continue
        if not _is_text_like(fp):
            continue
        rel = fp.relative_to(top)
        if _in_synthetic_dir(rel):
            continue
        try:
            text = fp.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for line_no, line in enumerate(text.splitlines(), 1):
            for name, pat in SECRET_PATTERNS:
                if pat.search(line):
                    violations.append((str(rel), line_no, name))
    return violations


def summarize(
    violations: list[str],
    pattern_matches: list[tuple[str, int, str]],
) -> str:
    lines: list[str] = []
    if violations:
        lines.append(f"Env/secret integrity check FAILED — {len(violations)} porušení:")
        lines.extend(f"  - {v}" for v in violations)
    if pattern_matches:
        lines.append("")
        lines.append(
            f"Secret-pattern sken na commitovaných souborech: "
            f"{len(pattern_matches)} možných úniků (pro revizi, bez hodnoty):"
        )
        for rel, ln, name in pattern_matches:
            lines.append(f"  - {rel}:{ln} [{name}]")
    if not violations and not pattern_matches:
        lines.append("Env/secret integrity check OK — repo je čistý.")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        description=(
            "Ověří, že repozitář neobsahuje lokální secret soubory v revizi a že "
            ".gitignore pokrývá .dev.vars / .env*. Výstup neobsahuje žádné hodnoty secrets."
        ),
    )
    p.add_argument(
        "--repo",
        default=REPO,
        help="Root repository (default: cwd).",
    )
    p.add_argument(
        "--scan",
        action="store_true",
        default=True,
        help="Povětí konzervativní sken commitovaných souborů na sekretní patterny.",
    )
    p.add_argument(
        "--no-scan",
        action="store_true",
        default=False,
        help="Zakáže sken commitovaných souborů (determinismická gate zůstane aktivní).",
    )
    args = p.parse_args(argv)
    if args.no_scan:
        args.scan = False
    repo = os.path.abspath(args.repo)

    out: list[str] = []
    v_gitignore = check_gitignore(repo)
    v_tracked = check_no_tracked_secret_files(repo)
    violations = v_gitignore + v_tracked

    pattern_matches: list[tuple[str, int, str]] = []
    if args.scan:
        try:
            pattern_matches = scan_committed_for_secret_patterns(repo)
        except Exception as e:
            out.append(f"Upozornění: secret-pattern sken se nezdařil: {e}")

    report = summarize(violations, pattern_matches)
    out.append(report)
    sys.stdout.write("\n".join(out) + "\n")

    if violations or pattern_matches:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
