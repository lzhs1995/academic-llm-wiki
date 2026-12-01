import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
PKG_DIR = REPO_ROOT / "config" / "global-agent-context"
SCRIPT_PATH = PKG_DIR / "sync_agent_context.py"
GUIDE_PATH = REPO_ROOT / "docs" / "global-context-engineering-guide.md"

# Guard against accidental commit of personal usernames, machine paths, or private infra names
PRIVACY_FORBIDDEN_RE = re.compile(
    r"(/Users/(?!zhangsan|alice|<)[A-Za-z0-9_-]+|C:\\Users\\(?!<)[A-Za-z0-9_-]+|"
    r"kookeey|链式代理|pragma-newapi|sub2api|omniroute|kiro-cc|chatflowsai|magpie-stations|"
    r"herdr-roster|cmux-agent)",
    re.IGNORECASE,
)


class TestGlobalAgentContext(unittest.TestCase):
    def test_package_layout_and_version(self) -> None:
        self.assertTrue(SCRIPT_PATH.is_file())
        self.assertTrue(GUIDE_PATH.is_file())
        version = (PKG_DIR / "VERSION").read_text(encoding="utf-8").strip()
        self.assertRegex(version, r"^\d+\.\d+\.\d+$")
        for name in ("common-core.md", "claude-extra.md", "codex-extra.md", "agy-extra.md"):
            self.assertTrue((PKG_DIR / "rules" / name).is_file(), f"Missing {name}")

    def test_zero_private_tokens_leaked(self) -> None:
        targets = list(PKG_DIR.rglob("*")) + [GUIDE_PATH]
        leaks = []
        for path in targets:
            if path.is_file() and path.suffix in {".md", ".py"}:
                content = path.read_text(encoding="utf-8")
                for match in PRIVACY_FORBIDDEN_RE.finditer(content):
                    leaks.append(f"{path.relative_to(REPO_ROOT)}: {match.group(0)}")
        self.assertEqual(leaks, [], f"Private or machine-specific token leaked: {leaks}")

    def test_sync_check_and_rollback_in_isolated_home(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            partner_home = Path(tmp) / "home_partner"
            (partner_home / ".claude").mkdir(parents=True)
            (partner_home / ".claude" / "CLAUDE.md").write_text("LEGACY_CLAUDE\n", encoding="utf-8")

            for flag in ("--dry-run", "--sync", "--check"):
                proc = subprocess.run(
                    [sys.executable, str(SCRIPT_PATH), "--target-home", str(partner_home), flag],
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(proc.returncode, 0, f"{flag} failed: {proc.stderr}\n{proc.stdout}")

            codex_md = (partner_home / ".codex" / "AGENTS.md").read_text(encoding="utf-8")
            self.assertIn("三端通用核心规则", codex_md)
            for line in codex_md.splitlines():
                self.assertNotRegex(line, r"^\s*@\S+", "Codex AGENTS.md must not have unexpanded @import")

            gemini_md = (partner_home / ".gemini" / "GEMINI.md").read_text(encoding="utf-8")
            self.assertIn("<PLAN>", gemini_md)
            self.assertIn("├────┼────┤", gemini_md)

            backup_root = partner_home / ".local" / "state" / "agent-context-backups"
            stamps = [p.name for p in backup_root.iterdir() if p.is_dir()]
            self.assertEqual(len(stamps), 1)

            rb = subprocess.run(
                [sys.executable, str(SCRIPT_PATH), "--target-home", str(partner_home), "--rollback", stamps[0]],
                capture_output=True,
                text=True,
            )
            self.assertEqual(rb.returncode, 0, rb.stderr)
            self.assertEqual((partner_home / ".claude" / "CLAUDE.md").read_text(encoding="utf-8"), "LEGACY_CLAUDE\n")


if __name__ == "__main__":
    unittest.main()
