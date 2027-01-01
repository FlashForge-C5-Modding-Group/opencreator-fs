import asyncio
import importlib.util
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

PATH = (pathlib.Path(__file__).resolve().parents[1] / "fs" / "usr" / "data"
        / "opencreator" / "moonraker" / "opencreator_updates.py")


def git(cwd, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", str(cwd), *args], check=True,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout.decode().strip()


def moonraker():
    """The parts of Moonraker's git_deploy.py that the component changes, with real git."""
    deploy = types.ModuleType("mk.components.update_manager.git_deploy")
    deploy.GIT_ENV_VARS = {}
    deploy.Channel = types.SimpleNamespace(DEV="dev", STABLE="stable")

    class GitRepo:
        def __init__(self, path, alias="klipper"):
            self.src_path, self.alias = path, alias
            self.git_remote, self.git_branch, self.head_detached = "origin", "main", False
            self.channel = deploy.Channel.DEV
            self.pinned_commit, self.git_operation_lock, self.ran = None, asyncio.Lock(), []

        def _verify_repo(self, check_remote=False):
            pass

        async def _run_git_cmd_async(self, cmd):
            self.ran.append(cmd)
            subprocess.run(["git", "-C", str(self.src_path)] + cmd.split(), check=True, stderr=subprocess.PIPE,
                           stdout=subprocess.PIPE, env=dict(os.environ, **deploy.GIT_ENV_VARS))

        async def is_ancestor(self, old, new):
            return subprocess.run(["git", "-C", str(self.src_path), "merge-base", "--is-ancestor", old, new]).returncode == 0

        async def fetch(self):
            await self._run_git_cmd_async("fetch origin --prune --progress")

        async def pull(self):
            await self._run_git_cmd_async("pull --progress")
    deploy.GitRepo = GitRepo
    manager = types.ModuleType("mk.components.update_manager")
    manager.git_deploy, manager.__path__ = deploy, []
    packages = {"mk": types.ModuleType("mk"), "mk.components": types.ModuleType("mk.components"),
                "mk.components.update_manager": manager, "mk.components.update_manager.git_deploy": deploy}
    with mock.patch.dict(sys.modules, packages):
        spec = importlib.util.spec_from_file_location("mk.components.opencreator_updates", PATH)
        component = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(component)
    return component, deploy


@unittest.skipUnless(shutil.which("git"), "needs git")
class SmallDownloadsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.server = self.tmp / "server"
        self.server.mkdir()
        git(self.server, "init", "-q", "-b", "main")
        for i in range(40):
            self.commit("history %d" % i)
        git(self.server, "branch", "old-work", "HEAD~30")
        self.component, self.deploy = moonraker()
        self.component.DEPTH = 10
        self.component.small_downloads()

    def commit(self, text):
        git(self.server, "commit", "-q", "--allow-empty", "-m", text)

    def checkout(self, *args, alias="klipper"):
        path = self.tmp / "checkout"
        git(self.tmp, "clone", "-q", *args, "file://%s" % self.server, str(path))
        return self.deploy.GitRepo(path, alias)

    def merge_old_branch(self):
        git(self.server, "checkout", "-q", "old-work")
        self.commit("from before the checkout")
        git(self.server, "checkout", "-q", "main")
        git(self.server, "merge", "-q", "--no-ff", "-m", "merge", "old-work")

    def commits(self, repo, ref):
        return int(git(repo.src_path, "rev-list", "--count", ref))

    def test_a_merge_of_an_old_branch_does_not_bring_the_history(self):
        repo = self.checkout("--depth", "1")
        self.merge_old_branch()
        asyncio.run(repo.fetch())
        self.assertLess(self.commits(repo, "origin/main"), 25)
        self.assertEqual(self.commits(repo, "HEAD..origin/main") > 0, True)
        self.commit("after the check")              # comes with the update itself
        asyncio.run(repo.pull())
        self.assertEqual(git(repo.src_path, "rev-parse", "HEAD"), git(self.server, "rev-parse", "main"))
        self.assertLess(self.commits(repo, "HEAD"), 25)
        self.assertEqual(self.deploy.GIT_ENV_VARS["GIT_CONFIG_COUNT"], "7")

    def test_a_checkout_older_than_that_still_updates(self):
        repo = self.checkout("--depth", "1")
        for i in range(15):
            self.commit("new %d" % i)
        asyncio.run(repo.fetch())
        self.assertEqual(self.commits(repo, "HEAD..origin/main"), 15)
        asyncio.run(repo.pull())
        self.assertEqual(git(repo.src_path, "rev-parse", "HEAD"), git(self.server, "rev-parse", "main"))

    def test_complete_checkouts_and_others_are_left_alone(self):
        short = ("--depth", "1")
        for args, alias, channel, pinned in (((), "klipper", "dev", None), (short, "timelapse", "dev", None),
                                             (short, "klipper", "stable", None), (short, "klipper", "dev", "12345678")):
            repo = self.checkout(*args, alias=alias)
            repo.channel, repo.pinned_commit = channel, pinned
            asyncio.run(repo.fetch())
            asyncio.run(repo.pull())
            self.assertEqual(repo.ran, ["fetch origin --prune --progress", "pull --progress"])
            shutil.rmtree(str(repo.src_path))

    def test_opencreator_finds_its_version(self):
        git(self.server, "tag", "0.3.0", "HEAD~3")
        repo = self.checkout("--depth", "1", "--single-branch", alias="opencreator")
        describe = lambda: git(repo.src_path, "describe", "--always", "--tags", "--long")
        self.assertNotIn("0.3.0", describe())
        asyncio.run(repo.fetch())
        self.assertTrue(describe().startswith("0.3.0-3-g"), describe())
        asyncio.run(repo.fetch())               # complete now: as Moonraker does it
        self.assertEqual(repo.ran[-1], "fetch origin --prune --progress")

    def test_only_once_when_moonraker_restarts(self):
        before = self.deploy.GitRepo.fetch
        self.component.small_downloads()
        self.assertIs(self.deploy.GitRepo.fetch, before)


if __name__ == "__main__":
    unittest.main()
