import pathlib
import re
import subprocess
import tempfile
import unittest

SCRIPT = pathlib.Path(__file__).resolve().parent.parent / "sync-skills.sh"
FUNCTION_RE = re.compile(r"^prefer_tool_dirs\(\) \{\n.*?^\}\n", re.MULTILINE | re.DOTALL)
SYSTEM_PATH = "/usr/bin:/bin"


def prefer_tool_dirs_source():
    match = FUNCTION_RE.search(SCRIPT.read_text())
    if match is None:
        raise AssertionError(f"prefer_tool_dirs not found in {SCRIPT}")
    return match.group(0)


def path_after_prefer_tool_dirs(home, starting_path):
    program = f'{prefer_tool_dirs_source()}prefer_tool_dirs\nprintf "%s" "$PATH"\n'
    result = subprocess.run(
        ["/bin/bash", "-c", program],
        env={"HOME": str(home), "PATH": starting_path},
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.split(":")


class PreferToolDirsTest(unittest.TestCase):
    def setUp(self):
        temporary_home = tempfile.TemporaryDirectory()
        self.addCleanup(temporary_home.cleanup)
        self.home = pathlib.Path(temporary_home.name)
        self.firewall_shim_dir = self.home / ".local" / "bin"
        self.fnm_node_dir = self.home / ".local" / "share" / "fnm" / "aliases" / "default" / "bin"
        self.bun_dir = self.home / ".bun" / "bin"
        for directory in (self.firewall_shim_dir, self.fnm_node_dir, self.bun_dir):
            directory.mkdir(parents=True)

    def assert_node_and_sfw_reachable_behind_shim(self, starting_path):
        path = path_after_prefer_tool_dirs(self.home, starting_path)
        shim_position = path.index(str(self.firewall_shim_dir))
        self.assertGreater(path.index(str(self.fnm_node_dir)), shim_position)
        self.assertGreater(path.index(str(self.bun_dir)), shim_position)

    def test_login_free_shell_gets_fnm_node_and_bun_sfw_behind_the_npx_shim(self):
        self.assert_node_and_sfw_reachable_behind_shim(SYSTEM_PATH)

    def test_inherited_shim_dir_still_precedes_fnm_npx(self):
        self.assert_node_and_sfw_reachable_behind_shim(f"{self.firewall_shim_dir}:{SYSTEM_PATH}")

    def test_inherited_shim_dir_still_precedes_prepended_nvm_node(self):
        nvm_node_dir = self.home / ".nvm" / "versions" / "node" / "v1" / "bin"
        nvm_node_dir.mkdir(parents=True)
        path = path_after_prefer_tool_dirs(self.home, f"{self.firewall_shim_dir}:{SYSTEM_PATH}")
        self.assertLess(path.index(str(self.firewall_shim_dir)), path.index(str(nvm_node_dir)))


if __name__ == "__main__":
    unittest.main()
