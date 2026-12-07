"""Handoff format and CLI tests, runnable without pytest."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "bin"))
import _handoff as H

VALID = '''+++
task = "[VERIFIED] Implement contract"
status = "complete"
output = "[VERIFIED] bin/_contract.py for Marco"
sources = ["[VERIFIED] python3 tests/run_all.py: ALL OK"]
next_owner = "[VERIFIED] Marco"
+++
# Handoff
## Claims
- [VERIFIED] Contract implemented; see bin/_contract.py.
- [INFERRED] Per-thread files reduce collisions.
- [UNKNOWN] Future rollout date.
'''


def run(*args):
    return subprocess.run([sys.executable, "-B", str(ROOT / "bin/spectrum"), "handoff", *args],
                          text=True, capture_output=True, timeout=10)


class HandoffTests(unittest.TestCase):
    def test_valid_statuses(self):
        for status in ("complete", "partial", "blocked"):
            self.assertEqual(H.validate(VALID.replace('"complete"', json.dumps(status))), [])

    def test_invalid_status(self):
        for status in ('"done"', '42', '[]', '""'):
            self.assertIn("status: expected complete|partial|blocked", H.validate(VALID.replace('"complete"', status)))

    def test_missing_fields(self):
        for field in H.REQUIRED:
            text = "\n".join(line for line in VALID.splitlines() if not line.startswith(field + " ="))
            self.assertIn(f"missing field: {field}", H.validate(text))

    def test_untagged_claims_and_fields(self):
        self.assertTrue(H.validate(VALID.replace("- [VERIFIED]", "-", 1)))
        self.assertTrue(H.validate(VALID.replace("[VERIFIED] Implement", "Implement")))
        self.assertTrue(H.validate(VALID + "An untagged paragraph.\n"))
        self.assertTrue(H.validate(VALID + "```\nuntagged example\n```\n"))

    def test_bad_front_matter_and_empty_values(self):
        for text in ("", VALID.replace("+++", "---"), VALID.replace('status = "complete"', 'status ='),
                     VALID.replace('sources = ["[VERIFIED] python3 tests/run_all.py: ALL OK"]', 'sources = []'),
                     VALID.replace('"[VERIFIED] Marco"', '""'), VALID.split("# Handoff")[0]):
            self.assertTrue(H.validate(text))

    def test_new_is_invalid_until_filled(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as raw:
            path = Path(raw) / "nested/handoff.md"
            self.assertEqual(run("new", str(path), "--thread-id", "thread-1").returncode, 0)
            self.assertIn('thread_id = "thread-1"', path.read_text())
            result = run("check", str(path), "--json")
            self.assertEqual(result.returncode, 1)
            self.assertFalse(json.loads(result.stdout)["ok"])
            self.assertEqual(run("new", str(path)).returncode, 1)
            path.write_text(VALID)
            self.assertEqual(run("check", str(path)).returncode, 0)

    def test_directory_and_json_errors(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as raw:
            folder = Path(raw)
            self.assertEqual(run("check", raw, "--json").returncode, 1)
            (folder / "good.md").write_text(VALID)
            (folder / "nested").mkdir()
            (folder / "nested/bad.md").write_text(VALID.replace('"complete"', '"done"'))
            result = run("check", raw, "--json")
            data = json.loads(result.stdout)
            self.assertEqual(result.returncode, 1)
            self.assertEqual(len(data["files"]), 2)
            self.assertEqual(data["files"][str(folder / "good.md")], [])
            (folder / "nested/bad.md").unlink()
            self.assertEqual(run("check", raw).returncode, 0)

    def test_missing_file_invalid_utf8_and_identifier(self):
        result = run("check", "/nonexistent/spectrum-handoff", "--json")
        self.assertEqual(result.returncode, 1)
        self.assertFalse(json.loads(result.stdout)["ok"])
        with tempfile.TemporaryDirectory(dir=ROOT) as raw:
            path = Path(raw) / "bad.md"
            path.write_bytes(b"\xff")
            self.assertEqual(run("check", str(path)).returncode, 1)
        with self.assertRaises(ValueError):
            H.render("../invalid")


if __name__ == "__main__":
    unittest.main()
