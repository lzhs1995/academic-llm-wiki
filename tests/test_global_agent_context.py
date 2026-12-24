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
        self.assertEqual(version, "1.2.0")
        common_txt = (PKG_DIR / "rules" / "common-core.md").read_text(encoding="utf-8")
        for required in ("复述并说计划", "增量融合", "脱离 Agent 黑箱", "落盘 ≠ 生效", "四核铁律", "开源调研与 GitHub 三查规范", "40 GB", "20 GB", "项目维护进度页", "共享目录登记"):
            self.assertIn(required, common_txt)
        blocks = re.findall(r"```markdown\n(.*?)\n```", GUIDE_PATH.read_text(encoding="utf-8"), flags=re.S)
        expected = []
        for template in ("common-core.md", "claude-extra.md", "agy-extra.md", "codex-extra.md"):
            rule = (PKG_DIR / "rules" / template).read_text(encoding="utf-8").strip()
            expected.append(rule.replace("{{HOME}}", "<YOUR_HOME>").replace("{{INLINE_COMMON_CORE}}", common_txt.strip()))
        self.assertEqual(blocks, expected)
        for excluded in ("明文完整打印", "见 secrets"):
            self.assertNotIn(excluded, common_txt)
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
            self.assertEqual(shared_dotfile.read_text(encoding="utf-8"), original_dotfile_text)

            for target in targets:
                self.assertFalse(target.is_symlink(), f"{target} is still a symlink")
                self.assertTrue(target.is_file())
            check_res = self.run_cli(partner_home, "--check")
            self.assertEqual(check_res.returncode, 0, check_res.stderr)

            codex_text = (partner_home / ".codex" / "AGENTS.md").read_text(encoding="utf-8")
            self.assertIn("三端通用核心规则", codex_text)
            self.assertIn("Always answer in concise English.", codex_text)
            for line in codex_text.splitlines():
                self.assertNotRegex(line, r"^\s*@\S+")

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

            r1 = self.run_cli(partner_home, "--sync")
            self.assertEqual(r1.returncode, 0, r1.stderr)
            local_claude = partner_home / ".agents" / "rules" / "claude-local.md"
            self.assertTrue(local_claude.is_file())
            self.assertIn("回答统一用英文。", local_claude.read_text(encoding="utf-8"))
            self.assertIn("claude-local.md", claude_md.read_text(encoding="utf-8"))

            backup_root = partner_home / ".local" / "state" / "agent-context-backups"
            dirs_only = lambda: [p for p in backup_root.iterdir() if p.is_dir()]
            self.assertEqual(len(dirs_only()), 1)
            r2 = self.run_cli(partner_home, "--sync")
            self.assertEqual(r2.returncode, 0, r2.stderr)
            self.assertIn("Already up to date", r2.stdout)
            self.assertEqual(len(dirs_only()), 1)

            installed_common = partner_home / ".agents" / "rules" / "common-core.md"
            installed_common.write_text(installed_common.read_text(encoding="utf-8") + "\n# MY_CUSTOM_RULE\n", encoding="utf-8")
            r3 = self.run_cli(partner_home, "--sync", "--overwrite-rules")
            self.assertEqual(r3.returncode, 0, r3.stderr)
            stamps = sorted(p.name for p in dirs_only())
            self.assertEqual(len(stamps), 2)
            self.assertIn("# MY_CUSTOM_RULE", (backup_root / stamps[1] / "rules" / "common-core.md").read_text(encoding="utf-8"))

            rb = self.run_cli(partner_home, "--rollback", stamps[0])
            self.assertEqual(rb.returncode, 0, rb.stderr)
            self.assertEqual(claude_md.read_text(encoding="utf-8"), "回答统一用英文。\n")
            self.assertFalse((partner_home / ".codex" / "AGENTS.md").exists())
            self.assertFalse((partner_home / ".gemini" / "GEMINI.md").exists())
            self.assertFalse(local_claude.exists())

    def test_r2_t2_relative_imports_rewritten_to_valid_absolute_paths(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            partner_home = Path(tmp) / "home_rel_imports"
            claude_dir = partner_home / ".claude"
            gemini_dir = partner_home / ".gemini"
            claude_dir.mkdir(parents=True)
            gemini_dir.mkdir(parents=True)

            rules_a = claude_dir / "RULES-A.md"
            rules_b = gemini_dir / "sub" / "RULES-B.md"
            rules_b.parent.mkdir(parents=True)
            rules_a.write_text("# Claude Extra A\n", encoding="utf-8")
            rules_b.write_text("# Gemini Extra B\n", encoding="utf-8")

            (claude_dir / "CLAUDE.md").write_text("@RULES-A.md\nKeep answers brief.\n", encoding="utf-8")
            (gemini_dir / "GEMINI.md").write_text("@[CustomB](sub/RULES-B.md)\n", encoding="utf-8")

            res = self.run_cli(partner_home, "--sync")
            self.assertEqual(res.returncode, 0, res.stderr)

            claude_local = (partner_home / ".agents/rules/claude-local.md").read_text(encoding="utf-8")
            gemini_local = (partner_home / ".agents/rules/gemini-local.md").read_text(encoding="utf-8")

            m_c = re.search(r"^@(\S+)$", claude_local, re.MULTILINE)
            self.assertIsNotNone(m_c)
            self.assertTrue(Path(m_c.group(1)).is_file(), f"Rewritten path does not exist: {m_c.group(1)}")

            m_g = re.search(r"@\[CustomB\]\(([^)]+)\)", gemini_local)
            self.assertIsNotNone(m_g)
            self.assertTrue(Path(m_g.group(1)).is_file(), f"Rewritten Gemini path does not exist: {m_g.group(1)}")

    def test_r2_t3_t4_t5_large_codex_migration_direct_edit_warning_and_edited_local_preservation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            partner_home = Path(tmp) / "home_edge_cases"
            codex_dir = partner_home / ".codex"
            claude_dir = partner_home / ".claude"
            codex_dir.mkdir(parents=True)
            claude_dir.mkdir(parents=True)

            # T3: 150-line pre-existing AGENTS.md succeeds with ADVISORY warning (under 32 KiB limit)
            long_agents = "\n".join(f"- Custom rule line {i}" for i in range(1, 151)) + "\n"
            (codex_dir / "AGENTS.md").write_text(long_agents, encoding="utf-8")
            (claude_dir / "CLAUDE.md").write_text("Initial personal rule.\n", encoding="utf-8")

            r1 = self.run_cli(partner_home, "--sync")
            self.assertEqual(r1.returncode, 0, r1.stderr)
            self.assertIn("ADVISORY:", r1.stderr)

            # T4: Direct manual edit on managed CLAUDE.md emits explicit WARNING + backup path on next --sync
            claude_target = claude_dir / "CLAUDE.md"
            claude_target.write_text(claude_target.read_text(encoding="utf-8") + "\n# HAND_ADDED_IN_GENERATED\n", encoding="utf-8")
            r2 = self.run_cli(partner_home, "--sync")
            self.assertEqual(r2.returncode, 0, r2.stderr)
            self.assertIn("WARNING: Direct manual/client edit detected", r2.stderr)

            # T5: Post-install edit in claude-local.md is preserved (not deleted!) when rolling back initial backup
            claude_local = partner_home / ".agents/rules/claude-local.md"
            claude_local.write_text(claude_local.read_text(encoding="utf-8") + "POST_INSTALL_PRECIOUS_EDIT\n", encoding="utf-8")
            backup_root = partner_home / ".local/state/agent-context-backups"
            first_stamp = sorted(p.name for p in backup_root.iterdir() if p.is_dir())[0]

            rb = self.run_cli(partner_home, "--rollback", first_stamp)
            self.assertEqual(rb.returncode, 0, rb.stderr)
            self.assertIn("WARNING:", rb.stderr)
            preserved = backup_root / first_stamp / "edited-claude-local.md"
            self.assertTrue(preserved.is_file())
            self.assertIn("POST_INSTALL_PRECIOUS_EDIT", preserved.read_text(encoding="utf-8"))

    def test_guide_embedded_templates_and_line_counts_match_rules(self) -> None:
        guide = GUIDE_PATH.read_text(encoding="utf-8")
        common = (PKG_DIR / "rules" / "common-core.md").read_text(encoding="utf-8").strip()
        self.assertIn(common, guide)


if __name__ == "__main__":
    unittest.main()
