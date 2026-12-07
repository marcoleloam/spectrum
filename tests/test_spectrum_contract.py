"""Thread contract tests, runnable without pytest."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "bin"))
import _contract as C


def run(*args, stdin=None):
    return subprocess.run([sys.executable, "-B", str(ROOT / "bin/spectrum"), *args],
                          input=stdin, text=True, capture_output=True, timeout=10)


def filled():
    text = C.render("Example")
    for example in C.EXAMPLES:
        text = text.replace(example, "Concrete task details in README.md; Marco receives the result.")
    return text.replace("<thread-id>", "mcp:fixture").replace("<normalized-id>", "mcp%3Afixture")


class ContractTests(unittest.TestCase):
    def test_valid(self):
        self.assertEqual(C.validate(filled()), [])

    def test_each_missing_section(self):
        for name in C.SECTIONS:
            with self.subTest(name=name):
                text = C.render("Example").replace(f"## {name}", "## Other")
                self.assertIn(f"missing section: ## {name}", C.validate(text))

    def test_each_empty_section(self):
        for name in C.SECTIONS:
            with self.subTest(name=name):
                text = C.render("Example")
                start = text.index(f"## {name}") + len(f"## {name}")
                end = text.find("\n## ", start)
                text = text[:start] + "\n<!-- comment -->\n" + (text[end:] if end != -1 else "")
                self.assertIn(f"empty section: ## {name}", C.validate(text))

    def test_each_default_required_in_forbidden(self):
        for rule in C.defaults().splitlines():
            self.assertTrue(any("missing global default" in error for error in C.validate(filled().replace(rule, ""))))
        text = C.render("Example").replace(C.defaults(), "No extra constraints.")
        self.assertTrue(C.validate(text + "\n## Appendix\n" + C.defaults()))

    def test_new_check_and_no_overwrite(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as raw:
            path = Path(raw) / "nested/prompt.md"
            self.assertEqual(run("prompt", "new", str(path), "--title", "Demo").returncode, 0)
            self.assertEqual(run("prompt", "check", str(path)).returncode, 1)
            before = path.read_bytes()
            self.assertEqual(run("prompt", "new", str(path)).returncode, 1)
            self.assertEqual(path.read_bytes(), before)

    def test_stdin_json_missing_forbidden(self):
        result = run("prompt", "check", "-", "--json", stdin=C.render("Demo").split("## Forbidden")[0])
        self.assertEqual(result.returncode, 1)
        self.assertIn("missing section: ## Forbidden", json.loads(result.stdout)["files"]["-"])

    def test_examples_and_duplicate_headings(self):
        self.assertTrue(C.validate("```md\n" + C.render("Demo") + "\n```"))
        self.assertTrue(C.validate(C.render("Demo") + "\n## Job\nAnother job"))

    def test_symlink_resolves_templates(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as raw:
            link = Path(raw) / "spectrum"
            link.symlink_to(ROOT / "bin/spectrum")
            path = Path(raw) / "prompt.md"
            result = subprocess.run([sys.executable, "-B", str(link), "prompt", "new", str(path)],
                                    capture_output=True, text=True, timeout=10, cwd=raw)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(C.validate(path.read_text()))

    def test_placeholder_sections_and_filled_prompt(self):
        errors = C.validate(C.render("Demo"))
        for section in ("Job", "Sources", "Judgment", "Output"):
            self.assertIn(f"placeholder text in section: {section}", errors)
        wrapped = C.render("Demo").replace("Describe the objective and", "Describe the objective\nand")
        self.assertIn("placeholder text in section: Job", C.validate(wrapped))
        self.assertEqual(run("prompt", "check", "-", stdin=filled()).returncode, 0)
        self.assertTrue(C.validate(filled().replace("## Job", "## Job\nTODO: implement")))
        self.assertTrue(C.validate(filled() + "\n## Output\n```\n<thread-id>\n```"))

    def test_bad_inputs(self):
        self.assertEqual(run("prompt", "check", "/nonexistent/spectrum-prompt").returncode, 1)
        with self.assertRaises(ValueError):
            C.render("injected\n## Job")


if __name__ == "__main__":
    unittest.main()
