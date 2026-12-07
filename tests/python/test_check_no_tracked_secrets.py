"""Unit tests pro scripts/check_no_tracked_secrets.py.

Zahrnuje negative/abuse scénáře:
- chybějící .gitignore pattern → porušení,
- .env.example zahazová no → porušení,
- tracked .dev.vars / .env* → porušení,
- sekret v zdrojovém souboru → sken flaguje,
- sken vyloučí syntetické složky (tests/fixtures/...),
- čistý repo → OK.
Výstup nikdy neobsahuje hodnotu secretu.

Note: testy jsou unittest.TestCase třídy, aby je CI (python3 -m unittest discover)
mohlo spustit. Skript check_no_tracked_secrets.py se načte přímo z file path
(nezávisle na sys.path / __init__.py).
"""
from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

_CHECK_PATH = os.path.join(
    os.path.dirname(os.path.realpath(__file__)), "..", "..", "scripts",
    "check_no_tracked_secrets.py",
)
_spec = importlib.util.spec_from_file_location("check_no_tracked_secrets", _CHECK_PATH)
assert _spec is not None, f"check script missing: {_CHECK_PATH}"
_check = importlib.util.module_from_spec(_spec)
sys.modules["check_no_tracked_secrets"] = _check
_spec.loader.exec_module(_check)
check = _check

_REPO_ROOT = os.path.abspath(
    os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..")
)

CORRECT_GITIGNORE = ".dev.vars\n.env\n.env.*\n!.env.example\n"


def _repo(
    tmp_path: Path,
    *,
    files: dict[str, str] | None = None,
    gitignore: str | None = None,
    commit: bool = True,
    force_add: list[str] | None = None,
) -> Path:
    if gitignore is not None:
        (tmp_path / ".gitignore").write_text(gitignore, encoding="utf-8")
    for rel, body in (files or {}).items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(body, encoding="utf-8")
    subprocess.run(
        ["git", "init"], cwd=str(tmp_path), capture_output=True, timeout=30, check=True,
    )
    subprocess.run(
        ["git", "config", "user.email", "t@t.t"], cwd=str(tmp_path),
        capture_output=True, timeout=30, check=True,
    )
    subprocess.run(
        ["git", "config", "user.name", "t"], cwd=str(tmp_path),
        capture_output=True, timeout=30, check=True,
    )
    subprocess.run(
        ["git", "add", "."], cwd=str(tmp_path), capture_output=True, timeout=30, check=True,
    )
    for f in (force_add or []):
        subprocess.run(
            ["git", "add", "-f", f], cwd=str(tmp_path),
            capture_output=True, timeout=30, check=True,
        )
    if commit:
        subprocess.run(
            ["git", "commit", "-m", "init"], cwd=str(tmp_path),
            capture_output=True, timeout=30, check=True,
        )
    return tmp_path


class CheckNoTrackedSecretsRealRepoTests(unittest.TestCase):
    """Ověření stavových invariant na skutečném repozitáři (worktree / main).
    V CI se spouští v rootu checkoutu — tady netestují temp repos."""

    def test_gitignore_full_clean_on_real_repo(self):
        v = check.check_gitignore(_REPO_ROOT)
        self.assertEqual(v, [], msg=f"unexpected violations: {v}")

    def test_env_example_not_ignored_on_real_repo(self):
        self.assertFalse(check.git_check_ignore(".env.example", _REPO_ROOT))

    def test_no_tracked_secret_files_clean_on_real_repo(self):
        v = check.check_no_tracked_secret_files(_REPO_ROOT)
        self.assertEqual(v, [], msg=f"unexpected tracked secret files: {v}")

    def test_all_checks_pass_on_clean_real_repo(self):
        v1 = check.check_gitignore(_REPO_ROOT)
        v2 = check.check_no_tracked_secret_files(_REPO_ROOT)
        pm = check.scan_committed_for_secret_patterns(_REPO_ROOT)
        self.assertEqual(v1, [])
        self.assertEqual(v2, [])
        self.assertEqual(pm, [], msg=f"unexpected pattern matches: {pm}")

    def test_main_exit_zero_on_clean_real_repo(self):
        code = check.main(argv=["--repo", str(_REPO_ROOT), "--no-scan"])
        self.assertEqual(code, 0, f"expected 0, got {code}")


class CheckNoTrackedSecretsNegativeTests(unittest.TestCase):
    """Negativní / abuse scénáře proti izolovaným temp repos."""

    def test_gitignore_missing_pattern_reports_dev_vars(self):
        with tempfile.TemporaryDirectory() as td:
            root = _repo(Path(td), gitignore=".env\n", files={}, commit=True)
            v = check.check_gitignore(str(root))
            self.assertTrue(any(".dev.vars" in x for x in v), v)
            self.assertTrue(any(".env.*" in x for x in v), v)

    def test_env_example_requires_reinclude(self):
        with tempfile.TemporaryDirectory() as td:
            root = _repo(
                Path(td),
                gitignore=".dev.vars\n.env\n.env.*\n",  # .env.example ignorován, žádné !.env.example
                files={},
                commit=True,
            )
            v = check.check_gitignore(str(root))
            self.assertEqual(len(v), 1, v)
            self.assertIn(".env.example", v[0], v)

    def test_tracked_dev_vars_is_flagged(self):
        with tempfile.TemporaryDirectory() as td:
            root = _repo(
                Path(td),
                gitignore=".env\n.env.*\n!.env.example\n",  # .dev.vars NENÍ v gitignore → bude tracked
                files={".dev.vars": "SECRET=super-tajna-hodnota-1234567890abc"},
                commit=True,
            )
            v_git = check.check_gitignore(str(root))
            v_tracked = check.check_no_tracked_secret_files(str(root))
            self.assertTrue(any(".dev.vars" in x for x in v_git), v_git)
            self.assertTrue(any(".dev.vars" in x for x in v_tracked), v_tracked)

    def test_tracked_env_local_is_flagged(self):
        with tempfile.TemporaryDirectory() as td:
            root = _repo(
                Path(td),
                gitignore=".dev.vars\n.env\n!.env.example\n",  # .env.* CHYBA → .env.local nebude ignorován → tracked
                files={".env.local": "TOKEN=super-tajny-token-1234567890xyz"},
                commit=True,
            )
            v_tracked = check.check_no_tracked_secret_files(str(root))
            self.assertTrue(any(".env.local" in x for x in v_tracked), v_tracked)

    def test_env_example_allowed_when_tracked(self):
        with tempfile.TemporaryDirectory() as td:
            root = _repo(
                Path(td),
                gitignore=CORRECT_GITIGNORE,
                files={".env.example": "# lokální proměnné\nENVIRONMENT=local\n"},
                commit=True,
            )
            v = check.check_no_tracked_secret_files(str(root))
            self.assertEqual(v, [], v)

    def test_gitignore_cross_check_reports_ignored_dev_vars(self):
        with tempfile.TemporaryDirectory() as td:
            root = _repo(
                Path(td),
                gitignore=".env\n.env.*\n!.env.example\n",  # .dev.vars CHYBA → nebude ignorován
                files={},
                commit=True,
            )
            v = check.check_gitignore(str(root))
            self.assertTrue(any(".dev.vars" in x for x in v), v)

    def test_secret_pattern_in_source_is_flagged(self):
        with tempfile.TemporaryDirectory() as td:
            root = _repo(
                Path(td),
                gitignore=CORRECT_GITIGNORE,
                files={"src/config.py": 'API_KEY = "akosicilk-radny-test-token-12345678901234567890"\n'},
                commit=True,
            )
            pm = check.scan_committed_for_secret_patterns(str(root))
            self.assertEqual(pm, [("src/config.py", 1, "generic_secret_value")], msg=pm)

    def test_scan_excludes_synthetic_dirs(self):
        with tempfile.TemporaryDirectory() as td:
            root = _repo(
                Path(td),
                gitignore=CORRECT_GITIGNORE,
                files={
                    "src/config.py": 'SECRET = "dlouhy-tajny-klic-12345678901234567890"\n',
                    "tests/test_foo.py": 'API_KEY = "test-fake-token-short-abcdefghij"\n',
                    "connectors/x/fixtures/data.json": '{"api_key": "fake-token-12345678901234567890"}\n',
                },
                commit=True,
            )
            pm = check.scan_committed_for_secret_patterns(str(root))
            self.assertEqual(pm, [("src/config.py", 1, "generic_secret_value")], msg=pm)

    def test_output_does_not_contain_secret_value(self):
        secret_value = "MOJE_TAJNA_HODNOTA_ktere_se_nemusi_vysvetlit-1234567890"
        with tempfile.TemporaryDirectory() as td:
            root = _repo(
                Path(td),
                gitignore=".env\n.env.*\n!.env.example\n",  # .dev.vars CHYBA → tracked
                files={".dev.vars": f"MY_SECRET={secret_value}\n"},
                commit=True,
            )
            v = check.check_no_tracked_secret_files(str(root))
            report = check.summarize(v, [])
            self.assertNotIn(secret_value, report, f"výstup nesmí obsahovat hodnotu secretu: {report!r}")
            self.assertIn(".dev.vars", report, f"výstup musí odkazovat na soubor: {report!r}")

    def test_main_exit_one_on_tracked_dev_vars(self):
        with tempfile.TemporaryDirectory() as td:
            root = _repo(
                Path(td),
                gitignore=".env\n.env.*\n!.env.example\n",
                files={".dev.vars": "SECRET=hodnota-1234567890"},
                commit=True,
            )
            code = check.main(argv=["--repo", str(root), "--no-scan"])
            self.assertEqual(code, 1, f"expected 1, got {code}")

    def test_main_exit_one_on_missing_gitignore_pattern(self):
        with tempfile.TemporaryDirectory() as td:
            root = _repo(Path(td), gitignore=".env\n", files={}, commit=True)
            code = check.main(argv=["--repo", str(root), "--no-scan"])
            self.assertEqual(code, 1, f"expected 1, got {code}")

    def test_main_exit_one_on_scan_match_without_deterministic_violation(self):
        with tempfile.TemporaryDirectory() as td:
            root = _repo(
                Path(td),
                gitignore=CORRECT_GITIGNORE,
                files={"src/config.py": 'API_KEY = "fake-long-token-12345678901234567890"\n'},
                commit=True,
            )
            code = check.main(argv=["--repo", str(root)])
            self.assertEqual(code, 1, f"expected 1 (scan match), got {code}")

    def test_main_exit_zero_on_scan_match_with_no_scan(self):
        with tempfile.TemporaryDirectory() as td:
            root = _repo(
                Path(td),
                gitignore=CORRECT_GITIGNORE,
                files={"src/config.py": 'API_KEY = "fake-long-token-12345678901234567890"\n'},
                commit=True,
            )
            code = check.main(argv=["--repo", str(root), "--no-scan"])
            self.assertEqual(code, 0, f"expected 0 (scan disabled), got {code}")
