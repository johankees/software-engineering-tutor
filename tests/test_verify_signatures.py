"""Tests for scripts/verify-signatures.sh, the `Commit signatures` CI job."""

import os
import pathlib
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts/verify-signatures.sh"
DEV = "dev@example.com"
BOT = "1+bot[bot]@users.noreply.github.com"


@unittest.skipUnless(shutil.which("gpg") and shutil.which("ssh-keygen"), "needs gpg and ssh-keygen")
class TestVerifySignatures(unittest.TestCase):
    """A throwaway SSH key stands in for a developer key, a throwaway GPG key for web-flow."""

    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.repo = self.tmp / "repo"
        gnupg = self.tmp / "gnupg"
        gnupg.mkdir(mode=0o700)
        self.env = {
            "PATH": os.environ["PATH"],
            "HOME": str(self.tmp),
            "GNUPGHOME": str(gnupg),
            "GIT_CONFIG_NOSYSTEM": "1",
        }
        self.addCleanup(subprocess.run, ["gpgconf", "--kill", "gpg-agent"], env=self.env, check=False)

        key = self.tmp / "dev_key"
        self.run_ok("ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key))
        pub = (self.tmp / "dev_key.pub").read_text(encoding="utf-8")
        (self.tmp / "allowed_signers").write_text(f'{DEV} namespaces="git" {pub}', encoding="utf-8")
        self.ssh_key = str(key)

        self.run_ok("gpg", "--batch", "--passphrase", "", "--quick-gen-key", "GitHub <noreply@github.com>", "ed25519", "sign", "never")
        listing = self.run_ok("gpg", "--batch", "--with-colons", "--list-keys").stdout
        self.web_flow = next(line.split(":")[9] for line in listing.splitlines() if line.startswith("fpr:"))

        self.run_ok("git", "init", "-q", "-b", "main", str(self.repo))
        self.git("config", "gpg.ssh.allowedSignersFile", str(self.tmp / "allowed_signers"))
        self.commit("base", author=DEV, committer=DEV)
        self.base = self.git("rev-parse", "HEAD").stdout.strip()

    def run_ok(self, *args, cwd=None, env=None):
        return subprocess.run(args, cwd=cwd, env=env or self.env, capture_output=True, text=True, check=True)

    def git(self, *args, env=None):
        return self.run_ok("git", *args, cwd=self.repo, env=env)

    def commit(self, msg, author, committer, sign=None):
        """sign: None (unsigned), "ssh" (developer key) or "gpg" (stand-in web-flow key)."""
        env = dict(
            self.env,
            GIT_AUTHOR_NAME="a",
            GIT_AUTHOR_EMAIL=author,
            GIT_COMMITTER_NAME="c",
            GIT_COMMITTER_EMAIL=committer,
        )
        opts = ["-c", "commit.gpgsign=false"]
        if sign == "ssh":
            opts = ["-c", "gpg.format=ssh", "-c", f"user.signingkey={self.ssh_key}", "-c", "commit.gpgsign=true"]
        elif sign == "gpg":
            opts = ["-c", "gpg.format=openpgp", "-c", f"user.signingkey={self.web_flow}", "-c", "commit.gpgsign=true"]
        self.git(*opts, "commit", "-q", "--allow-empty", "-m", msg, env=env)

    def verify(self, bot=None):
        env = dict(self.env, WEB_FLOW_FINGERPRINT=self.web_flow)
        if bot:
            env["BOT_EMAIL"] = bot
        return subprocess.run(
            ["sh", str(SCRIPT), self.base, "HEAD"], cwd=self.repo, env=env, capture_output=True, text=True, check=False
        )

    def test_trusted_key_matching_committer_passes(self):
        self.commit("feat: x", author=DEV, committer=DEV, sign="ssh")
        self.assertEqual(self.verify().returncode, 0)

    def test_unsigned_commit_fails(self):
        self.commit("feat: x", author=DEV, committer=DEV)
        result = self.verify()
        self.assertEqual(result.returncode, 1)
        self.assertIn("signature status N", result.stderr)

    def test_trusted_key_other_committer_fails(self):
        self.commit("feat: x", author=DEV, committer="other@example.com", sign="ssh")
        self.assertIn("committer is other@example.com", self.verify().stderr)

    def test_web_flow_commit_by_bot_passes_in_bot_mode(self):
        self.commit("chore: release", author=BOT, committer="noreply@github.com", sign="gpg")
        result = self.verify(bot=BOT)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("web-flow for", result.stdout)

    def test_web_flow_commit_fails_without_bot_mode(self):
        self.commit("chore: release", author=BOT, committer="noreply@github.com", sign="gpg")
        self.assertEqual(self.verify().returncode, 1)

    def test_web_flow_commit_by_someone_else_fails_in_bot_mode(self):
        self.commit("fix: edit in the web UI", author=DEV, committer="noreply@github.com", sign="gpg")
        result = self.verify(bot=BOT)
        self.assertEqual(result.returncode, 1)
        self.assertIn(f"author is {DEV}", result.stderr)

    def test_rebased_bot_commit_fails_in_bot_mode(self):
        # "Update branch" with rebase: the bot stays author, GitHub can't sign the copy.
        self.commit("chore: release", author=BOT, committer=DEV)
        result = self.verify(bot=BOT)
        self.assertEqual(result.returncode, 1)
        self.assertIn("signature status N", result.stderr)

    def test_developer_commit_on_bot_pr_passes(self):
        self.commit("chore: release", author=BOT, committer="noreply@github.com", sign="gpg")
        self.commit("fix: follow-up", author=DEV, committer=DEV, sign="ssh")
        self.assertEqual(self.verify(bot=BOT).returncode, 0)


if __name__ == "__main__":
    unittest.main()
