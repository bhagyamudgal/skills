import os
import pathlib
import re
import shutil
import subprocess
import tempfile
import unittest

REFERENCE = pathlib.Path(__file__).resolve().parents[2] / "skills" / "done" / "references" / "readiness-card.md"
FUNCTION_NAME = "create_verified_snapshot"
BASH_BLOCK = re.compile(r"```bash\n(.*?)```", re.DOTALL)
REMOVAL_COMMAND = re.compile(r"\b(?:rm|unlink|rmdir|shred|trap)\b")
FAILURE_MESSAGE = "Could not create an isolated verified-content snapshot"
DECLARED_PATHS = ("modified.txt", "deleted.txt", "added.txt", "link", "tool.sh")
SYMLINK_MODE = "120000"
EXECUTABLE_MODE = "100755"
FIXTURE_IDENTITY = {
    "GIT_AUTHOR_NAME": "Fixture", "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
    "GIT_COMMITTER_NAME": "Fixture", "GIT_COMMITTER_EMAIL": "fixture@example.invalid",
}
INHERITED_GIT_VARIABLES = ("GIT_INDEX_FILE", "GIT_DIR", "GIT_WORK_TREE")


def read_snapshot_block():
    blocks = [block for block in BASH_BLOCK.findall(REFERENCE.read_text()) if FUNCTION_NAME in block]
    if len(blocks) != 1:
        raise AssertionError(f"expected one bash block that defines {FUNCTION_NAME}, found {len(blocks)}")
    return blocks[0]


class SnapshotCommandCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        scratch = tempfile.TemporaryDirectory(prefix="done-snapshot-")
        cls.addClassCleanup(scratch.cleanup)
        cls.scratch = pathlib.Path(scratch.name)
        cls.repository = cls.scratch / "repository"
        cls.repository.mkdir()
        temporary_files = cls.scratch / "tmp"
        temporary_files.mkdir()
        cls.environment = {
            **{name: value for name, value in os.environ.items() if name not in INHERITED_GIT_VARIABLES},
            **FIXTURE_IDENTITY,
            "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "TMPDIR": str(temporary_files),
        }
        cls.block = read_snapshot_block()
        cls._commit_the_base()
        cls._dirty_the_worktree()
        cls.status_before = cls._git("status", "--porcelain=v1", "--untracked-files=all")
        cls.index_before = (cls.repository / ".git" / "index").read_bytes()
        cls.run_result = cls._run_block("bash", DECLARED_PATHS)
        cls.index_after = (cls.repository / ".git" / "index").read_bytes()
        cls.status_after = cls._git("status", "--porcelain=v1", "--untracked-files=all")
        cls.tree = cls.run_result.stdout.strip()
        cls.entries = cls._read_tree_entries(cls.tree) if cls.run_result.returncode == 0 else {}

    @classmethod
    def _git(cls, *arguments):
        return subprocess.run(["git", *arguments], cwd=cls.repository, env=cls.environment,
                              capture_output=True, text=True, check=True).stdout

    @classmethod
    def _commit_the_base(cls):
        cls._git("init", "-q", "-b", "main")
        for name, content in (("kept.txt", "kept\n"), ("modified.txt", "old\n"), ("deleted.txt", "gone\n"),
                              ("undeclared.txt", "head\n"), ("tool.sh", "echo old\n")):
            (cls.repository / name).write_text(content)
        cls._git("add", "--all")
        cls._git("commit", "-q", "-m", "base")

    @classmethod
    def _dirty_the_worktree(cls):
        (cls.repository / "modified.txt").write_text("new\n")
        (cls.repository / "deleted.txt").unlink()
        (cls.repository / "added.txt").write_text("added\n")
        (cls.repository / "undeclared.txt").write_text("dirty\n")
        (cls.repository / "link").symlink_to("kept.txt")
        tool = cls.repository / "tool.sh"
        tool.write_text("echo new\n")
        tool.chmod(0o755)
        (cls.repository / "folder").mkdir()
        (cls.repository / "folder" / "inside.txt").write_text("inside\n")

    @classmethod
    def _run_block(cls, shell, declared_paths):
        script = cls.scratch / f"snapshot-{shell}-{len(declared_paths)}.sh"
        script.write_text(f"declared_paths=({' '.join(declared_paths)})\n{cls.block}\n"
                          "printf '%s\\n' \"$verified_content_snapshot\"\n")
        return subprocess.run([shell, str(script)], cwd=cls.repository, env=cls.environment,
                              capture_output=True, text=True, check=False)

    @classmethod
    def _read_tree_entries(cls, tree):
        entries = {}
        for line in cls._git("ls-tree", "-r", tree).splitlines():
            details, path = line.split("\t", 1)
            mode, _kind, blob = details.split()
            entries[path] = (mode, blob)
        return entries


class SnapshotCommandTextTest(unittest.TestCase):
    def test_the_command_removes_nothing(self):
        self.assertIsNone(REMOVAL_COMMAND.search(read_snapshot_block()))


class SnapshotTreeTest(SnapshotCommandCase):
    def test_the_command_exits_zero(self):
        self.assertEqual(self.run_result.returncode, 0, self.run_result.stderr)

    def test_a_modified_path_carries_its_worktree_bytes(self):
        self.assertEqual(self.entries["modified.txt"][1], self._git("hash-object", "modified.txt").strip())

    def test_a_deleted_path_is_absent(self):
        self.assertNotIn("deleted.txt", self.entries)

    def test_an_added_path_is_present(self):
        self.assertEqual(self.entries["added.txt"][1], self._git("hash-object", "added.txt").strip())

    def test_a_symlink_keeps_its_mode(self):
        self.assertEqual(self.entries["link"][0], SYMLINK_MODE)

    def test_an_executable_keeps_its_mode(self):
        self.assertEqual(self.entries["tool.sh"][0], EXECUTABLE_MODE)

    def test_an_undeclared_dirty_path_stays_at_head(self):
        self.assertEqual(self.entries["undeclared.txt"][1], self._git("rev-parse", "HEAD:undeclared.txt").strip())

    def test_the_real_index_keeps_its_bytes(self):
        self.assertEqual(self.index_after, self.index_before)

    def test_the_worktree_status_is_unchanged(self):
        self.assertEqual(self.status_after, self.status_before)

    def test_a_diff_against_the_tree_equals_a_diff_against_its_index(self):
        index = self.scratch / "comparison-index"
        environment = {**self.environment, "GIT_INDEX_FILE": str(index)}
        subprocess.run(["git", "read-tree", self.tree], cwd=self.repository, env=environment, check=True)
        through_index = subprocess.run(["git", "diff", "--cached", "--no-ext-diff", "HEAD", "--"],
                                       cwd=self.repository, env=environment, capture_output=True, text=True, check=True)
        self.assertEqual(self._git("diff", "--no-ext-diff", "HEAD", self.tree, "--"), through_index.stdout)


class SnapshotFailureTest(SnapshotCommandCase):
    def test_a_declared_directory_fails_closed(self):
        self.assertNotEqual(self._run_block("bash", ("folder",)).returncode, 0)

    def test_a_failure_names_itself_on_stderr(self):
        self.assertIn(FAILURE_MESSAGE, self._run_block("bash", ("folder",)).stderr)

    def test_an_empty_declared_set_fails_closed(self):
        self.assertNotEqual(self._run_block("bash", ()).returncode, 0)


@unittest.skipUnless(shutil.which("zsh"), "zsh is not installed")
class SnapshotUnderZshTest(SnapshotCommandCase):
    def test_zsh_builds_the_same_tree_as_bash(self):
        self.assertEqual(self._run_block("zsh", DECLARED_PATHS).stdout.strip(), self.tree)


if __name__ == "__main__":
    unittest.main(verbosity=2)
