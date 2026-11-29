"""Tests that runnable programs in the pages build and print what the page says.

Run with `python -m unittest discover -s tests`. Needs Go.
"""

import os
import pathlib
import re
import subprocess
import tempfile
import textwrap
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
BYTECODE_PAGE = ROOT / "docs" / "fundamentals" / "compilers-and-bytecode.md"

FENCE = re.compile(r"^( *)```(\w+)\n(.*?)^\1```$", re.S | re.M)


def code_blocks(text, lang):
    """Return the dedented code blocks of one language, in page order."""
    return [textwrap.dedent(m[3]) for m in FENCE.finditer(text) if m[2] == lang]


def section(text, heading):
    """Return the text from a level-2 heading up to the next one."""
    start = text.index(f"\n## {heading}\n")
    end = text.find("\n## ", start + 1)
    return text[start : end if end != -1 else None]


def run_go(src):
    with tempfile.TemporaryDirectory() as tmp:
        (pathlib.Path(tmp) / "go.mod").write_text("module example\n\ngo 1.27\n", encoding="utf-8")
        (pathlib.Path(tmp) / "main.go").write_text(src, encoding="utf-8")
        env = {**os.environ, "GOTOOLCHAIN": "local"}
        return subprocess.run(
            ["go", "run", "."], cwd=tmp, env=env, capture_output=True, text=True, check=True, timeout=120
        ).stdout


class TestBytecodeVM(unittest.TestCase):
    def setUp(self):
        self.text = section(BYTECODE_PAGE.read_text(encoding="utf-8"), "Build your own bytecode VM")
        self.blocks = code_blocks(self.text, "go")
        self.full = next(b for b in self.blocks if b.startswith("package main"))

    def test_full_program_contains_every_part(self):
        for part in self.blocks:
            if part is not self.full:
                self.assertIn(part.strip(), self.full, "a code block on the page is missing from the full main.go")

    def test_full_program_prints_the_shown_output(self):
        after_output = self.text[self.text.index("\nOutput:\n") :]
        expected = code_blocks(after_output, "text")[0]
        self.assertEqual(run_go(self.full), expected)


if __name__ == "__main__":
    unittest.main()
