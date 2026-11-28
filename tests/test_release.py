"""Tests for the release setup: version files agree, PR titles are checked."""

import json
import pathlib
import re
import subprocess
import tomllib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SEMVER = re.compile(r"\d+\.\d+\.\d+")


def check_title(title):
    return subprocess.run(
        ["sh", str(ROOT / "scripts/check-pr-title.sh"), title],
        capture_output=True,
        text=True,
        check=False,
    )


class TestVersion(unittest.TestCase):
    def setUp(self):
        self.version = (ROOT / "version.txt").read_text(encoding="utf-8").strip()

    def test_version_txt_is_semver(self):
        self.assertRegex(self.version, rf"^{SEMVER.pattern}$")

    def test_manifest_matches_version_txt(self):
        manifest = json.loads((ROOT / ".release-please-manifest.json").read_text(encoding="utf-8"))
        # Empty until the first release; release-please then writes the version.
        if manifest:
            self.assertEqual(manifest["."], self.version)

    def test_site_footer_shows_version(self):
        text = (ROOT / "zensical.toml").read_text(encoding="utf-8")
        copyright_line = next(line for line in text.splitlines() if line.startswith("copyright"))
        # release-please's generic updater changes the first version on this line only.
        self.assertTrue(copyright_line.endswith("# x-release-please-version"))
        self.assertEqual(SEMVER.findall(copyright_line), [self.version])
        copyright_value = tomllib.loads(text)["project"]["copyright"]
        self.assertIn(f"Version {self.version}", copyright_value)
        self.assertIn("Written by AI", copyright_value)

    def test_release_please_updates_the_footer(self):
        config = json.loads((ROOT / "release-please-config.json").read_text(encoding="utf-8"))
        extra = config["packages"]["."]["extra-files"]
        self.assertIn({"type": "generic", "path": "zensical.toml"}, extra)

    def test_content_commits_are_releasable(self):
        # release-please skips a release when the changelog is empty, and only
        # visible sections count. On this site, content is the product.
        config = json.loads((ROOT / "release-please-config.json").read_text(encoding="utf-8"))
        visible = {s["type"] for s in config["packages"]["."]["changelog-sections"] if not s.get("hidden")}
        self.assertTrue({"feat", "fix", "docs"} <= visible)

    def test_tags_match_the_tag_ruleset(self):
        # The tag ruleset protects refs/tags/v*. A component prefix in the tag
        # (software-engineering-tutor-v1.0.0) would slip past it.
        config = json.loads((ROOT / "release-please-config.json").read_text(encoding="utf-8"))
        self.assertIs(config["packages"]["."].get("include-component-in-tag"), False)
        self.assertIs(config.get("include-v-in-tag"), True)
        ruleset = json.loads((ROOT / ".github/rulesets/release-tags.json").read_text(encoding="utf-8"))
        self.assertEqual(ruleset["conditions"]["ref_name"]["include"], ["refs/tags/v*"])

    def test_release_starts_as_draft_with_tag(self):
        # Published releases are immutable, so the ebook must be attached to a
        # draft. The tag must exist at once, or release-please loses track.
        config = json.loads((ROOT / "release-please-config.json").read_text(encoding="utf-8"))
        self.assertIs(config.get("draft"), True)
        self.assertIs(config.get("force-tag-creation"), True)

    def test_workflow_publishes_after_upload(self):
        workflow = (ROOT / ".github/workflows/release-please.yml").read_text(encoding="utf-8")
        upload = workflow.index("gh release upload")
        self.assertGreater(workflow.index("gh release edit", upload), upload)
        self.assertIn("--draft=false", workflow[upload:])


class TestPRTitle(unittest.TestCase):
    def test_valid_titles(self):
        for title in [
            "feat(site): add versioning",
            "docs: fix a typo in the TCP page",
            "feat!: move every page under /course/",
            "fix(go)!: rename the orders API",
            "chore(main): release 1.4.0",
            "build(deps): bump prettier from 3.10.1 to 3.11.0",
            "ci(deps): bump the actions group with 2 updates",
        ]:
            with self.subTest(title=title):
                result = check_title(title)
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_invalid_titles(self):
        for title in [
            "Add a page",
            "feat: ends with a period.",
            "feat:no space",
            "Feat: capital type",
            "feature: unknown type",
            "fix(Scope): capital scope",
            "fix(): empty scope",
            "docs:  two spaces",
            "docs: " + "x" * 101,
            "feat: first line\nsecond line",
        ]:
            with self.subTest(title=title):
                self.assertNotEqual(check_title(title).returncode, 0)

    def test_title_is_data_not_code(self):
        result = check_title("feat: $(touch /tmp/pwned) `id`")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(pathlib.Path("/tmp/pwned").exists())


if __name__ == "__main__":
    unittest.main()
