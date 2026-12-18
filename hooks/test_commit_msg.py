"""hooks/commit-msg refuses AGENT's commits that name no session, through real git commands."""
import os
import pathlib
import subprocess
import tempfile
import unittest

HOOK = pathlib.Path(__file__).resolve().parent / "commit-msg"
AGENT = "agent@example.com"
SESSION = "Amp-Thread-ID: https://ampcode.com/threads/T-1"
CONFIG_HOOKS = subprocess.run(
    ["git", "-c", "hook.probe.event=commit-msg", "-c", "hook.probe.command=true",
     "hook", "list", "commit-msg"], capture_output=True).returncode == 0


class CommitMsg(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = pathlib.Path(self.tmp.name)
        (root / "hooks").mkdir()
        (root / "hooks" / "commit-msg").symlink_to(HOOK)
        self.repo = root / "repo"
        self.env = {**os.environ, "GIT_CONFIG_GLOBAL": str(root / "gitconfig"),
                    "GIT_CONFIG_NOSYSTEM": "1", "AMP_THREAD_ID": "T-1"}
        self.git("config", "--global", "desire.agentEmail", AGENT, cwd=root)
        self.git("init", "-q", "-b", "main", str(self.repo), cwd=root)
        for key, value in [("user.name", "agent"), ("user.email", AGENT),
                           ("core.hooksPath", str(root / "hooks")), ("commit.gpgsign", "false")]:
            self.git("config", key, value)
        self.git("commit", "-q", "--allow-empty", "-m", "base\n\n" + SESSION)

    def tearDown(self):
        self.tmp.cleanup()

    def git(self, *args, cwd=None, check=True):
        return subprocess.run(["git", *args], cwd=cwd or self.repo, env=self.env,
                              capture_output=True, text=True, check=check)

    def commit(self, message, *extra):
        before = self.git("rev-parse", "HEAD").stdout
        result = self.git("commit", "-q", "--allow-empty", "-m", message, *extra, check=False)
        return result, self.git("rev-parse", "HEAD").stdout != before

    def test_agent_commit_without_trailer_is_refused(self):
        result, made = self.commit("subject")
        self.assertFalse(made)
        self.assertIn("Amp-Thread-ID: https://ampcode.com/threads/T-1", result.stderr)

    def test_agent_commit_naming_its_session_is_made(self):
        for trailer in (SESSION, "Agent-Session: claude-session-42"):
            with self.subTest(trailer=trailer):
                self.assertTrue(self.commit("subject\n\nbody\n\n" + trailer)[1])

    def test_session_line_outside_the_trailer_block_does_not_count(self):
        self.assertFalse(self.commit(f"subject\n\n{SESSION}\n\nA closing paragraph.")[1])

    def test_placeholder_does_not_name_a_session(self):
        self.assertFalse(self.commit("subject\n\nAgent-Session: <the session's link or ID>")[1])

    def test_environment_and_local_config_do_not_turn_it_off(self):
        self.env["AGENT_EMAIL"] = "other@example.com"
        self.git("config", "desire.agentEmail", "other@example.com")
        self.assertFalse(self.commit("subject")[1])

    @unittest.skipUnless(CONFIG_HOOKS, "git has no config hooks (2.54 or later)")
    def test_installed_hook_reads_agent_from_config(self):
        root = pathlib.Path(self.tmp.name)
        (root / "config.env").write_text(f"AGENT_EMAIL= {AGENT} \n")
        self.git("config", "--global", "--unset", "desire.agentEmail")
        self.env["HOME"] = str(root)
        self.git("config", "--unset", "core.hooksPath")
        subprocess.run([str(HOOK.parent / "install"), str(root / "config.env")],
                       env=self.env, capture_output=True, check=True)
        self.assertTrue((root / ".config" / "desire" / "commit-msg").exists())
        self.assertFalse(self.commit("subject")[1])
        self.assertTrue(self.commit("subject\n\n" + SESSION)[1])
        self.assertTrue(self.commit("subject", "--author", "Human <human@example.com>")[1])

    def test_another_author_needs_no_trailer(self):
        self.assertTrue(self.commit("subject", "--author", "Human <human@example.com>")[1])

    def test_agent_merge_without_trailer_is_refused(self):
        self.git("checkout", "-q", "-b", "side")
        self.commit("side\n\n" + SESSION)
        self.git("checkout", "-q", "main")
        self.commit("main\n\n" + SESSION)
        self.assertNotEqual(self.git("merge", "--no-edit", "side", check=False).returncode, 0)
        self.assertEqual(self.git("rev-list", "--count", "--merges", "HEAD").stdout.strip(), "0")


if __name__ == "__main__":
    unittest.main()
