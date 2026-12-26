import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import context_budget  # noqa: E402
import critic_gate  # noqa: E402
import handoff_pack  # noqa: E402
import patch_guard  # noqa: E402


class TestPatchGuard(unittest.TestCase):
    def test_apply_and_rollback_on_syntax_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "app.py"
            p.write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")

            # Valid surgical patch
            blk = patch_guard.PatchBlock("app.py", "return a + b", "return int(a) + int(b)")
            res = patch_guard.apply_single_block(blk, Path(tmp))
            self.assertTrue(res.ok)
            self.assertIn("int(a) + int(b)", p.read_text(encoding="utf-8"))

            # Broken syntax patch -> must roll back atomically
            bad_blk = patch_guard.PatchBlock("app.py", "return int(a) + int(b)", "return (int(a) +")
            bad_res = patch_guard.apply_single_block(bad_blk, Path(tmp))
            self.assertFalse(bad_res.ok)
            self.assertTrue(bad_res.rolled_back)
            self.assertIn("return int(a) + int(b)", p.read_text(encoding="utf-8"))

    def test_ambiguous_and_fuzzy_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "dup.py"
            p.write_text("x = 1\ny = 2\nx = 1\n", encoding="utf-8")

            amb = patch_guard.apply_single_block(patch_guard.PatchBlock("dup.py", "x = 1", "x = 9"), Path(tmp))
            self.assertFalse(amb.ok)
            self.assertIn("Ambiguous", amb.message)

            miss = patch_guard.apply_single_block(patch_guard.PatchBlock("dup.py", "y = 22", "y = 3"), Path(tmp))
            self.assertFalse(miss.ok)
            self.assertIn("Closest match at line", miss.message)

    def test_path_traversal_rejected_and_empty_replace_parses(self):
        with tempfile.TemporaryDirectory() as tmp:
            res = patch_guard.apply_single_block(patch_guard.PatchBlock("../outside.py", "a", "b"), Path(tmp))
            self.assertFalse(res.ok)
            self.assertIn("Path traversal rejected", res.message)

            patch_text = "app.py\n<<<<<<< SEARCH\nold_line\n=======\n>>>>>>> REPLACE\n"
            blocks = patch_guard.parse_patch_blocks(patch_text)
            self.assertEqual(len(blocks), 1)
            self.assertEqual(blocks[0].replace, "")


class TestContextBudget(unittest.TestCase):
    def test_repomap_respects_budget_and_ranks_symbols(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "core.py").write_text("class Engine:\n    def run(self, x):\n        return x\n", encoding="utf-8")
            (root / "cli.py").write_text("from core import Engine\ndef main():\n    return Engine().run(1)\n", encoding="utf-8")

            text, stats = context_budget.build_repomap(root, max_tokens=500)
            self.assertIn("core.py", text)
            self.assertIn("class Engine", text)
            self.assertLessEqual(stats["estimated_tokens"], 500)

    def test_lint_agents_md_flags_vague_rules(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "AGENTS.md"
            f.write_text("# Rules\nPlease be thorough and think step by step.\n", encoding="utf-8")
            rep = context_budget.lint_agents_md(f)
            self.assertTrue(rep["ok"])
            self.assertGreaterEqual(len(rep["warnings"]), 2)


class TestHandoffPack(unittest.TestCase):
    def test_create_verify_and_tamper_detection(self):
        pack = handoff_pack.create_pack(
            task_id="T-7",
            goal="Implement token bucket",
            from_agent="@worker",
            to_agent="@reviewer",
            files_touched=["src/bucket.py"],
            verification_cmd="python3 -m unittest",
            verification_passed=True,
            next_action="Review edge cases",
        )
        ok_res = handoff_pack.verify_pack(pack)
        self.assertTrue(ok_res["ok"])

        # Tamper with payload -> digest must fail
        pack["payload"]["goal"] = "Tampered goal"
        bad_res = handoff_pack.verify_pack(pack)
        self.assertFalse(bad_res["ok"])
        self.assertTrue(any("SHA-256 mismatch" in e for e in bad_res["errors"]))


class TestCriticGate(unittest.TestCase):
    def test_detects_lazy_elision_and_passes_clean_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            clean = root / "ok.py"
            clean.write_text("def hello():\n    return 'world'\n", encoding="utf-8")
            self.assertEqual(critic_gate.scan_files(root), [])

            lazy = root / "lazy.py"
            lazy.write_text("# " + "... rest of code ...\n", encoding="utf-8")
            findings = critic_gate.scan_files(root)
            self.assertEqual(len(findings), 1)
            self.assertEqual(findings[0]["kind"], "lazy_elision")

    def test_external_symlink_does_not_crash_scan(self):
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as outside:
            ext_file = Path(outside) / "secret.py"
            ext_file.write_text("x = 1\n", encoding="utf-8")
            link = Path(tmp) / "link.py"
            link.symlink_to(ext_file)
            self.assertEqual(critic_gate.scan_files(Path(tmp)), [])


if __name__ == "__main__":
    unittest.main()
