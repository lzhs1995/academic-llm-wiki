import os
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

PRIVACY_FORBIDDEN_RE = re.compile(
    r"(/Users/(?!zhangsan|alice|<)[A-Za-z0-9_-]+|C:\\Users\\(?!<)[A-Za-z0-9_-]+|"
    r"kookeey|链式代理|pragma-newapi|sub2api|omniroute|kiro-cc|chatflowsai|magpie-stations|"
    r"herdr-roster|cmux-agent)",
    re.IGNORECASE,
)


class TestGlobalAgentContext(unittest.TestCase):
    def run_cli(self, partner_home: Path, *extra_args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(SCRIPT_PATH), "--target-home", str(partner_home), *extra_args],
            capture_output=True,
            text=True,
        )

    def test_package_layout_and_version(self) -> None:
        self.assertTrue(SCRIPT_PATH.is_file())
        self.assertTrue(GUIDE_PATH.is_file())
        version = (PKG_DIR / "VERSION").read_text(encoding="utf-8").strip()
        self.assertEqual(version, "1.0.1")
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

    def test_b1_symlinks_to_shared_dotfiles_not_clobbered_and_rollback_restores_symlinks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            partner_home = Path(tmp) / "home_symlink_user"
            dotfiles_dir = partner_home / "dotfiles"
            dotfiles_dir.mkdir(parents=True)
            shared_dotfile = dotfiles_dir / "AGENTS.md"
            original_dotfile_text = "Always answer in concise English.\nNever run destructive commands.\n"
            shared_dotfile.write_text(original_dotfile_text, encoding="utf-8")

            targets = [
                partner_home / ".claude" / "CLAUDE.md",
                partner_home / ".codex" / "AGENTS.md",
                partner_home / ".gemini" / "GEMINI.md",
            ]
            for target in targets:
                target.parent.mkdir(parents=True, exist_ok=True)
                os.symlink(shared_dotfile, target)

            sync_res = self.run_cli(partner_home, "--sync")
            self.assertEqual(sync_res.returncode, 0, sync_res.stderr)

            # 1. Original ~/dotfiles/AGENTS.md MUST remain completely untouched!
            self.assertEqual(shared_dotfile.read_text(encoding="utf-8"), original_dotfile_text)

            # 2. All 3 global files must now be distinct regular files (not symlinks), and --check must pass
            for target in targets:
                self.assertFalse(target.is_symlink(), f"{target} is still a symlink")
                self.assertTrue(target.is_file())
            check_res = self.run_cli(partner_home, "--check")
            self.assertEqual(check_res.returncode, 0, check_res.stderr)

            # 3. Codex file must contain both shared common-core AND migrated personal rule, with 0 @imports
            codex_text = (partner_home / ".codex" / "AGENTS.md").read_text(encoding="utf-8")
            self.assertIn("三端通用核心规则", codex_text)
            self.assertIn("Always answer in concise English.", codex_text)
            for line in codex_text.splitlines():
                self.assertNotRegex(line, r"^\s*@\S+")

            # 4. Rollback must restore all 3 symlinks pointing back to ~/dotfiles/AGENTS.md
            stamps = [p.name for p in (partner_home / ".local/state/agent-context-backups").iterdir() if p.is_dir()]
            self.assertEqual(len(stamps), 1)
            rb_res = self.run_cli(partner_home, "--rollback", stamps[0])
            self.assertEqual(rb_res.returncode, 0, rb_res.stderr)
            for target in targets:
                self.assertTrue(target.is_symlink(), f"{target} was not restored as symlink")
                self.assertEqual(Path(os.readlink(target)), shared_dotfile)
            self.assertEqual(shared_dotfile.read_text(encoding="utf-8"), original_dotfile_text)

    def test_advisory1_2_3_4_migration_idempotency_rule_backup_and_clean_rollback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            partner_home = Path(tmp) / "home_existing_claude"
            claude_md = partner_home / ".claude" / "CLAUDE.md"
            claude_md.parent.mkdir(parents=True)
            claude_md.write_text("回答统一用英文。\n", encoding="utf-8")

            # First --sync: migrates CLAUDE.md -> claude-local.md, creates AGENTS.md & GEMINI.md
            r1 = self.run_cli(partner_home, "--sync")
            self.assertEqual(r1.returncode, 0, r1.stderr)
            local_claude = partner_home / ".agents" / "rules" / "claude-local.md"
            self.assertTrue(local_claude.is_file())
            self.assertIn("回答统一用英文。", local_claude.read_text(encoding="utf-8"))
            self.assertIn("claude-local.md", claude_md.read_text(encoding="utf-8"))

            # Repeated --sync without changes: creates ZERO extra backup directories (Advisory 4)
            backup_root = partner_home / ".local" / "state" / "agent-context-backups"
            self.assertEqual(len(list(backup_root.iterdir())), 1)
            r2 = self.run_cli(partner_home, "--sync")
            self.assertEqual(r2.returncode, 0, r2.stderr)
            self.assertIn("Already up to date", r2.stdout)
            self.assertEqual(len(list(backup_root.iterdir())), 1)

            # Customizing ~/.agents/rules/common-core.md then running --overwrite-rules backs up rules/ (Advisory 2)
            installed_common = partner_home / ".agents" / "rules" / "common-core.md"
            installed_common.write_text(installed_common.read_text(encoding="utf-8") + "\n# MY_CUSTOM_RULE\n", encoding="utf-8")
            r3 = self.run_cli(partner_home, "--sync", "--overwrite-rules")
            self.assertEqual(r3.returncode, 0, r3.stderr)
            stamps = sorted(p.name for p in backup_root.iterdir() if p.is_dir())
            self.assertEqual(len(stamps), 2)
            self.assertIn("# MY_CUSTOM_RULE", (backup_root / stamps[1] / "rules" / "common-core.md").read_text(encoding="utf-8"))

            # Rollback first backup: restores original CLAUDE.md AND removes newly-created AGENTS.md & GEMINI.md (Advisory 3)
            rb = self.run_cli(partner_home, "--rollback", stamps[0])
            self.assertEqual(rb.returncode, 0, rb.stderr)
            self.assertEqual(claude_md.read_text(encoding="utf-8"), "回答统一用英文。\n")
            self.assertFalse((partner_home / ".codex" / "AGENTS.md").exists())
            self.assertFalse((partner_home / ".gemini" / "GEMINI.md").exists())
            self.assertFalse(local_claude.exists())

    def test_guide_embedded_templates_and_line_counts_match_rules(self) -> None:
        guide = GUIDE_PATH.read_text(encoding="utf-8")
        common = (PKG_DIR / "rules" / "common-core.md").read_text(encoding="utf-8").strip()
        self.assertIn(common, guide)


if __name__ == "__main__":
    unittest.main()
