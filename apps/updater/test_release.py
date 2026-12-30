"""The updates of the page (SPEC-360): `updater.py release look` with a stand-in for GitHub and real git repositories, and `release install`, whose
agent is the stand-in of test_care.py. No request leaves this Mac."""

import contextlib
import hashlib
import io
import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

import care
import release
import store_copy
import updater
from test_care import NOW, PAUSE, Case
from test_updater import Fake, git

HERE = Path(release.__file__).parent
IMAGE = 'IMAGE = "sha256:{}"\nOTHER = 1\n'
FILES = {
    "app.txt": "one", "pnpm-lock.yaml": "locked: 1\n", "apps/search/uv.lock": "locked = 1\n", "apps/updater/build_package.py": (HERE / "build_package.py").read_text(),
    release.STORE_FORMS: 'HISTORY = "sync.sqlite"\nSCHEMAS = {HISTORY: ("one",)}\n',
    "apps/mdfy-pipeline/src/memory_os/harness_worker.py": IMAGE.format(1), "apps/graph/src/kos_graph/harness/pins.py": IMAGE.format(1),
    "apps/mdfy-pipeline/docling-runtime/requirements.txt": "docling==1\n",
    "apps/mdfy-pipeline/src/memory_os/converters/docling_structured_child.py": 'OCR_MODELS = {\n    "a": "1",\n}\nMORE = 1\n',
}
CURL = """#!/bin/sh
echo "$@" >> "$HOME/asked"
[ -f "$HOME/no network" ] && exit 6
cat "$HOME/latest"
"""


class GitHub(Case):
    def setUp(self):
        super().setUp()
        self.config.clone.mkdir()
        self.source, self.remote = self.home / "source", self.home / "github.git"
        self.source.mkdir()
        git(self.source, "init", "-q", "-b", "main")
        git(self.home, "init", "-q", "--bare", "-b", "main", str(self.remote))
        self.first = self.version("v1.0.2", **FILES)
        git(self.home, "clone", "-q", "--no-local", str(self.remote), str(self.config.clone))
        git(self.config.clone, "checkout", "-q", "--detach", self.first)
        curl = self.home / "curl"
        curl.write_text(CURL)
        curl.chmod(0o755)
        for name, value in (("CURL", str(curl)), ("REMOTE", f"file://{self.remote}"), ("PRESS_WAIT_S", 0)):
            patch = mock.patch.object(release, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.folder = self.state / release.FOLDER
        self.package = self.folder / release.PACKAGE

    def version(self, tag=None, branch="main", **files):
        """A commit on GitHub, with its tag."""
        for name, text in (files or {"app.txt": str(tag)}).items():
            place = self.source / name
            place.parent.mkdir(parents=True, exist_ok=True)
            place.write_text(text)
        git(self.source, "add", "-A")
        git(self.source, "commit", "-qm", str(tag))
        if tag:
            git(self.source, "tag", "-am", tag, tag)
        git(self.source, "push", "-q", str(self.remote), branch, *([tag] if tag else []))
        return git(self.source, "rev-parse", "HEAD")

    def latest(self, tag, status=200, **more):
        said = {"tag_name": tag, "draft": False, "prerelease": False, "published_at": "2026-12-29T10:00:00Z", "body": "<b>$(id)</b>", **more}
        (self.home / "latest").write_text(json.dumps(said) + str(status))

    def main(self, *words):
        """`(exit code, the line)`"""
        out = io.StringIO()
        with redirect_stdout(out), mock.patch.object(updater, "configure_log"):
            code = updater.main(["release", *words, "--clone", str(self.config.clone), "--state", str(self.state), "--plist", str(self.plist)])
        self.assertEqual(out.getvalue().count("\n"), 1)
        return code, json.loads(out.getvalue())

    def refused(self, code):
        self.assertEqual(self.main("look"), (1, {"format": 1, "refused": code}))
        return self.looked()

    def found(self):
        code, line = self.main("look")
        self.assertEqual((code, set(line)), (0, {"format", "checked", "ready"}))
        return line["ready"]

    def looked(self):
        return json.loads((self.folder / release.LOOK).read_text())

    def requests(self):
        return len((self.home / "asked").read_text().splitlines()) if (self.home / "asked").exists() else 0


def files_of(folder: Path) -> dict:
    """Every file with its content and the time it was written."""
    return {str(path.relative_to(folder)): (path.stat().st_mtime_ns, hashlib.sha256(path.read_bytes()).hexdigest()) for path in folder.rglob("*") if path.is_file()}


class Look(GitHub):
    def test_a_newer_release_is_got_ready(self):
        second = self.version("v1.0.3", **{release.STORE_FORMS: 'HISTORY = "sync.sqlite"\nSCHEMAS = {HISTORY: ("two",)}\n'})
        self.version()      # `main` has gone on since
        self.latest("v1.0.3")
        before = files_of(self.config.clone)
        self.assertEqual(self.found(), "v1.0.3")
        self.assertEqual(self.looked(), {
            "format": 1, "checkedAt": care.stamp(NOW), "failed": None, "installed": {"commit": self.first, "tag": "v1.0.2"},
            "ready": {"tag": "v1.0.3", "commit": second, "prerequisite": self.first, "notes": release.NOTES + "v1.0.3", "minutes": 5, "byHand": False}})
        self.assertEqual(files_of(self.config.clone), before)           # the installed clone is only read
        manifest = json.loads((self.package / updater.MANIFEST).read_text())
        self.assertEqual((manifest["schemas_before"], manifest["schemas_after"]), ({"sync.sqlite": ["one"]}, {"sync.sqlite": ["two"]}))
        self.assertEqual(sorted(path.name for path in self.folder.iterdir()), [release.LOOK, release.LOOK_LOCK, release.PACKAGE, release.REPO])
        # A second look builds nothing. One whose package is not whole any more builds it anew.
        built = files_of(self.package)
        self.assertEqual((self.found(), files_of(self.package)), ("v1.0.3", built))
        (self.package / "code.bundle").write_bytes(b"cut")
        self.assertEqual((self.found(), self.requests()), ("v1.0.3", 3))
        config = updater.Config(clone=self.config.clone, state=self.home / "elsewhere", install_commands=())
        self.assertEqual(updater.run_update(self.package, config, Fake(self.config.clone), "u1"), "done")       # and the updater takes it
        self.assertEqual(git(self.config.clone, "rev-parse", "HEAD"), second)

    def test_nothing_of_the_person_goes_with_the_request(self):
        self.latest("v1.0.2")
        (self.home / ".gitconfig").write_text(f'[url "file:///nowhere"]\n\tinsteadOf = file://{self.remote}\n')
        with mock.patch.dict(os.environ, {"GIT_DIR": "/nowhere", "https_proxy": "http://127.0.0.1:1"}):
            self.assertIsNone(self.found())
        asked = (self.home / "asked").read_text().split()
        self.assertEqual((asked[0], asked[-1]), ("-q", release.LATEST))     # -q: without the person's .curlrc
        self.assertNotIn(self.first, " ".join(asked))

    def test_no_release_that_leads_on(self):
        """The installed one, an older one, and one beside it. What was ready before goes."""
        ready = self.version("v1.0.3")
        git(self.source, "checkout", "-q", "--orphan", "beside")
        self.version("v3.0.0", branch="beside")
        git(self.source, "checkout", "-q", "main")
        for installed, tag in ((ready, "v1.0.3"), (ready, "v1.0.2")):
            with self.subTest(tag=tag):
                git(self.config.clone, "checkout", "-q", "--detach", self.first)
                self.latest("v1.0.3")
                self.assertEqual(self.found(), "v1.0.3")
                self.latest(tag)
                git(self.config.clone, "fetch", "-q", "origin")
                git(self.config.clone, "checkout", "-q", "--detach", installed)
                self.assertIsNone(self.found())
                self.assertEqual((self.looked()["ready"], self.looked()["installed"], self.package.exists()), (None, {"commit": ready, "tag": "v1.0.3"}, False))
        for words in (["checkout", "-q", "--orphan", "own"], ["commit", "-qm", "a change of the person"]):
            git(self.config.clone, *words)
        self.latest("v1.0.3")
        self.assertIsNone(self.found())
        self.assertIsNone(self.looked()["installed"]["tag"])

    def test_what_is_no_release(self):
        self.version("v1.0.3")
        self.latest("v1.0.3")
        self.found()
        former = self.looked()
        git(self.source, "checkout", "-q", "-b", "beside")
        self.version("v1.0.4", branch="beside")
        git(self.source, "tag", "v1.0.5-rc1")
        git(self.source, "push", "-q", str(self.remote), "v1.0.5-rc1")
        for told in ({"tag": "latest"}, {"tag": "v1.0.5-rc1"}, {"tag": "v1.0.03"}, {"tag": None}, {"tag": "v1.0.3", "draft": True}, {"tag": "v1.0.3", "prerelease": True},
                     {"tag": "v1.0.3", "published_at": None}, {"tag": "v1.0.4"}, {"tag": "v9.9.9"}):       # a tag that is not on main, and one that is not there
            with self.subTest(**told):
                self.latest(**told)
                self.assertEqual(self.refused("metadata"), {**former, "failed": "metadata"})
        (self.home / "latest").write_text("[]200")
        self.refused("metadata")
        self.assertTrue(release.fits(self.package, former["ready"]["commit"], self.first))

    def test_github_does_not_answer(self):
        """The version that was ready stays so, and the time of the check is that of the last answer."""
        self.version("v1.0.3")
        self.latest("v1.0.3")
        self.found()
        former = self.looked()
        with mock.patch.object(care.time, "time", lambda: NOW + 5000):
            (self.home / "no network").touch()
            self.assertEqual(self.refused("offline"), {**former, "failed": "offline"})
            (self.home / "no network").unlink()
            for status in (403, 404, 500):
                self.latest("v1.0.3", status=status)
                self.assertEqual(self.refused("github"), {**former, "failed": "github"})
            self.latest("v1.0.3")
            with mock.patch.object(release, "REMOTE", "https://127.0.0.1:1/x.git"):         # the network goes between the two
                self.assertEqual(self.refused("offline"), {**former, "failed": "offline", "checkedAt": care.stamp(NOW + 5000)})
            self.assertEqual((self.found(), self.looked()["failed"]), ("v1.0.3", None))

    def test_a_first_look_without_network(self):
        (self.home / "no network").touch()
        self.assertEqual(self.refused("offline"), {"format": 1, "checkedAt": None, "failed": "offline", "installed": {"commit": self.first, "tag": None}, "ready": None})

    def test_without_git_and_without_setup(self):
        with mock.patch.object(store_copy, "git_program", return_value=None):
            self.assertEqual(self.refused("git_missing")["failed"], "git_missing")
        self.assertEqual(self.requests(), 0)
        (self.state / "setup.json").unlink()
        shutil.rmtree(self.folder)
        self.assertEqual(self.main("look"), (1, {"format": 1, "refused": "not_set_up"}))
        self.assertFalse(self.folder.exists())

    def test_a_package_that_cannot_be_built(self):
        self.version("v1.0.3", **{release.STORE_FORMS: "SCHEMAS = "})
        self.latest("v1.0.3")
        self.assertIsNone(self.refused("prepare_failed")["ready"])
        self.version("v1.0.4", **{release.STORE_FORMS: FILES[release.STORE_FORMS]})
        self.latest("v1.0.4")
        self.assertEqual(self.found(), "v1.0.4")

    def test_a_look_that_is_cut_while_it_builds(self):
        """The server ends a look that lasts too long, or the power goes."""
        self.version("v1.0.3")
        self.latest("v1.0.3")
        cut = subprocess.Popen([sys.executable, "-B", "-c", f"""
import sys, time
import release, updater
release.CURL, release.REMOTE = {release.CURL!r}, {release.REMOTE!r}
real = release.build_package
def slow(clone):
    module = real(clone)
    build = module.build
    def built(*given, **more):
        build(*given, **more)
        print("built", flush=True)
        time.sleep(60)
    module.build = built
    return module
release.build_package = slow
updater.main(sys.argv[1:])
""", "release", "look", "--clone", str(self.config.clone), "--state", str(self.state), "--plist", str(self.plist)], cwd=HERE, stdout=subprocess.PIPE, start_new_session=True)
        self.assertEqual(cut.stdout.readline(), b"built\n")
        self.assertEqual(self.main("look"), (1, {"format": 1, "refused": "busy"}))         # two looks at once
        os.killpg(cut.pid, signal.SIGKILL)
        cut.communicate()
        self.assertEqual((self.package.exists(), (self.folder / release.LOOK).exists(), len(list(self.folder.glob(release.NEW + "*")))), (False, False, 1))
        self.assertEqual((self.found(), list(self.folder.glob(release.NEW + "*"))), ("v1.0.3", []))

    def test_a_git_that_outlives_its_look_keeps_the_next_one_away(self):
        self.version("v1.0.3")
        self.latest("v1.0.3")
        with release._alone(self.folder, 0) as lock:
            left = subprocess.Popen(["/bin/sleep", "60"], pass_fds=(lock,))
        self.assertEqual(self.main("look"), (1, {"format": 1, "refused": "busy"}))
        left.kill()
        left.wait()
        self.assertEqual(self.found(), "v1.0.3")

    def test_a_look_beside_an_update(self):
        """It keeps its hands off the package while one is at work or was asked for a moment ago. A copy at work does not hold it back."""
        self.version("v1.0.3")
        self.latest("v1.0.3")
        lock = updater.UpdaterLock(self.state)
        for kind in ("update", "recover"):
            self.assertTrue(lock.acquire(kind))
            self.assertEqual(self.main("look"), (1, {"format": 1, "refused": "busy"}))
            lock.release()
        (self.state / updater.MARKER).write_text("u1")
        self.assertEqual(self.main("look"), (1, {"format": 1, "refused": "busy"}))
        (self.state / updater.MARKER).unlink()
        taken = self.state / "updates" / "u1"
        for ago, folder in ((500, False), (500, True), (800, True)):        # a look of the agent may still take it, or has taken it
            with self.subTest(ago=ago, taken=folder):
                self.write(care.UPDATE, {"id": "u1", "at": care.stamp(NOW - ago), "commit": self.first})
                taken.mkdir(parents=True, exist_ok=True) if folder else None
                self.assertEqual(self.main("look"), (1, {"format": 1, "refused": "busy"}))
        self.assertEqual((self.requests(), (self.folder / release.LOOK).exists()), (0, False))
        taken.rmdir()
        self.write(care.UPDATE, {"id": "u1", "at": care.stamp(NOW - 700), "commit": self.first})        # the page has said by now that nobody took it
        self.assertTrue(lock.acquire("store"))
        self.assertEqual(self.found(), "v1.0.3")
        lock.release()

    def test_the_look_after_an_update_and_a_clean_clone(self):
        """The installed commit is another one, and git has thrown away what this repository had borrowed."""
        second = self.version("v1.0.3")
        git(self.config.clone, "fetch", "-q", "--no-tags", "origin", "main:refs/heads/seen")         # so `repo.git` takes nothing over: the clone has it
        self.latest("v1.0.3")
        self.assertEqual(self.found(), "v1.0.3")
        git(self.config.clone, "update-ref", "-d", "refs/heads/seen")
        for name in git(self.config.clone, "for-each-ref", "--format=%(refname)", "refs/remotes").split():
            git(self.config.clone, "update-ref", "--no-deref", "-d", name)
        for words in (["reflog", "expire", "--expire=now", "--all"], ["gc", "-q", "--prune=now"]):
            git(self.config.clone, *words)
        self.assertNotEqual(subprocess.run(["git", "-C", str(self.config.clone), "cat-file", "-e", second], capture_output=True).returncode, 0)
        shutil.rmtree(self.package)
        self.assertEqual(self.found(), "v1.0.3")
        git(self.config.clone, "fetch", "-q", str(self.package / "code.bundle"), "+refs/heads/*:refs/kwiz-update/*")         # as the updater does
        git(self.config.clone, "checkout", "-q", "--detach", second)
        third = self.version("v1.0.10")
        self.latest("v1.0.10")
        self.assertEqual((self.found(), self.looked()["ready"]["commit"], self.looked()["ready"]["prerequisite"]), ("v1.0.10", third, second))
        self.assertEqual(self.looked()["installed"], {"commit": second, "tag": "v1.0.3"})

    def test_a_repository_of_the_look_that_is_damaged(self):
        self.version("v1.0.3")
        self.latest("v1.0.3")
        self.found()
        git(self.home, "init", "-q", "-b", "main", ".")         # a person's own repository above it is left alone
        above = files_of(self.home / ".git")
        for harm in (lambda repo: (repo / "HEAD").unlink(), lambda repo: (repo / "HEAD").write_text("x"), lambda repo: [shutil.rmtree(repo / "objects")],
                     lambda repo: [path.chmod(0o644) or path.write_bytes(b"x") for path in repo.glob("objects/pack/*.pack")]):
            harm(self.folder / release.REPO)
            shutil.rmtree(self.package, ignore_errors=True)
            self.assertEqual((self.found(), files_of(self.home / ".git")), ("v1.0.3", above))

    def test_the_first_look_after_an_update_without_network(self):
        """The page names the installed version all the same."""
        second = self.version("v1.0.3")
        self.latest("v1.0.3")
        self.found()
        git(self.config.clone, "fetch", "-q", "origin")
        git(self.config.clone, "checkout", "-q", "--detach", second)
        (self.home / "no network").touch()
        self.assertEqual(self.refused("offline")["installed"], {"commit": second, "tag": "v1.0.3"})

    def test_how_long_it_takes_and_what_no_button_can_do(self):
        child = "apps/mdfy-pipeline/src/memory_os/converters/docling_structured_child.py"
        harness, pins = "apps/mdfy-pipeline/src/memory_os/harness_worker.py", "apps/graph/src/kos_graph/harness/pins.py"
        for number, (files, minutes, hand) in enumerate((
                ({"apps/search/uv.lock": "locked = 2\n"}, 15, False), ({"pnpm-lock.yaml": "locked: 2\n"}, 15, False), ({"apps/deep/er/uv.lock": "x"}, 5, False),
                ({harness: FILES[harness] + "# more\n", child: FILES[child] + "MORE = 2\n"}, 5, False), ({harness: IMAGE.format(2)}, 5, True), ({pins: IMAGE.format(2)}, 5, True),
                ({child: FILES[child].replace('"1"', '"2"')}, 5, True), ({"apps/mdfy-pipeline/docling-runtime/requirements.txt": "docling==2\n"}, 5, True)), 3):
            with self.subTest(files=list(files)):
                git(self.source, "reset", "-q", "--hard", self.first)
                git(self.source, "push", "-qf", str(self.remote), "main")
                self.version(f"v1.0.{number}", **files)
                self.latest(f"v1.0.{number}")
                self.assertEqual(self.found(), f"v1.0.{number}")
                ready = self.looked()["ready"]
                self.assertEqual((ready["minutes"], ready["byHand"]), (minutes, hand))
        for name, text in release.BY_HAND.items():          # they are still found in the files of this version
            whole = (HERE.parents[1] / name).read_text()
            self.assertTrue(text is None or release.re.findall(text, whole, release.re.M | release.re.S if "{" in text else release.re.M), name)


class Press(GitHub):
    """`release install`: the request, and the agent that takes it."""

    def setUp(self):
        super().setUp()
        self.agents = []
        self.second = self.version("v1.0.3")
        self.latest("v1.0.3")
        self.found()
        for patch in (mock.patch.object(care, "make_app", lambda: Path("app")), mock.patch.object(care.os, "setsid"), mock.patch.object(care, "_let_go")):
            patch.start()
            self.addCleanup(patch.stop)

    def look_takes(self, config, asked):
        """The agent, loaded by the button: its first look begins at once."""
        self.agents.append((asked, self.read(care.UPDATE)))
        (self.state / "updates" / self.read(care.UPDATE)["id"]).mkdir(parents=True)
        return True

    def test_the_press(self):
        with mock.patch.object(care, "write_agent", self.look_takes):
            code, line = self.main("install", self.second)
        (asked, wish), = self.agents
        self.assertEqual((code, line, asked), (0, {"format": 1, "id": wish["id"]}, True))
        self.assertEqual(wish, {"id": line["id"], "at": care.stamp(NOW), "commit": self.second})
        self.assertNotIn("kickstart", str(self.ran))
        self.assertIn("release.install(", (HERE / "updater.py").read_text())         # by this the page's server knows such a program

    def test_the_agent_is_loaded_and_started_until_it_takes_the_press(self):
        """Also where no disk was ever chosen, and while a look is at work that began before."""
        self.answers = {"launchctl print": (113, b"")}
        kicks = []

        def run(command, limit=0):
            if "kickstart" in str(command):
                kicks.append(command)
                if len(kicks) == 3:
                    (self.state / "updates" / self.read(care.UPDATE)["id"]).mkdir(parents=True)
            return self.run_program(command, limit)
        waited = [0]
        with mock.patch.object(care, "run", run), mock.patch.object(care.time, "sleep", lambda seconds: waited.append(seconds)), \
                mock.patch.object(care.time, "monotonic", lambda: sum(waited)):
            self.assertEqual(self.main("install", self.second)[0], 0)
        self.assertEqual([command[1] for command in self.ran], ["print", "bootstrap", "kickstart", "kickstart", "kickstart"])
        self.assertEqual(kicks[0], ["/bin/launchctl", "kickstart", f"gui/{os.getuid()}/kw.test.backup"])
        self.assertTrue((self.home / "Library/LaunchAgents/kw.test.backup.plist").is_file())
        self.assertFalse((self.state / care.LOCK).exists() or (self.state / care.OWN).exists())     # and the page's server knows no schedule of copies by it

    def test_a_press_that_nobody_has_taken_gives_way_to_the_next(self):
        """The person has switched Knowledge OS on in Login Items and presses "Try again": only a press loads that agent and starts it."""
        for ago in (60, 130, 700, 1000):
            with self.subTest(ago=ago):
                self.agents = []
                self.write(care.UPDATE, {"id": "first", "at": care.stamp(NOW - ago), "commit": self.second})
                with mock.patch.object(care, "write_agent", self.look_takes):
                    code, line = self.main("install", self.second)
                self.assertEqual((code, self.agents), (0, [(True, {"id": line["id"], "at": care.stamp(NOW), "commit": self.second})]))
                self.assertNotEqual(line["id"], "first")

    def test_a_press_that_is_taken_at_the_last_moment_stays(self):
        first = {"id": "first", "at": care.stamp(NOW - 130), "commit": self.second}
        self.write(care.UPDATE, first)

        def at_work(config, roots, wait=0):         # the last thing the next press asks
            (self.state / "updates" / "first").mkdir(parents=True)
            return self.work
        with mock.patch.object(care, "write_agent", self.look_takes), mock.patch.object(care, "at_work", at_work):
            self.assertEqual(self.main("install", self.second), (1, {"format": 1, "refused": "busy"}))
        self.assertEqual((self.read(care.UPDATE), self.agents), (first, []))

    def test_a_restore_that_was_asked_for_goes_first(self):
        """The update would run before it, and the restore would then be too old to be taken. One that nobody took, and one whose look was cut, hold no
        update back for ever."""
        for kind, taken, ago, held in (("restore", False, 60, True), ("restore", False, 601, False), ("list", False, 60, True), ("restore", True, 60, True),
                                       ("restore", True, 901, False), ("restore", "ended", 60, False)):
            with self.subTest(kind=kind, taken=taken, ago=ago):
                self.agents = []
                self.write(care.RESTORE, {"id": "r1", "at": care.stamp(NOW - ago), "kind": kind, "copy": "c"})
                self.write(care.RESTORE_STATE, {"id": "r1" if taken else "r0", "ended": care.stamp(NOW) if taken == "ended" else None})
                before = files_of(self.state)
                with mock.patch.object(care, "write_agent", self.look_takes):
                    code, line = self.main("install", self.second)
                if held:
                    self.assertEqual((code, line, self.agents), (1, {"format": 1, "refused": "busy"}, []))
                    self.assertEqual({name: text for name, text in files_of(self.state).items() if name != care.REQUEST_LOCK},
                                     {name: text for name, text in before.items() if name != care.REQUEST_LOCK})
                else:
                    self.assertEqual((code, len(self.agents)), (0, 1))
                    shutil.rmtree(self.state / "updates")
                    os.unlink(self.state / care.UPDATE)

    def test_a_refusal_changes_nothing(self):
        def refused(code, commit=self.second):
            before = files_of(self.state)
            self.assertEqual(self.main("install", commit), (1, {"format": 1, "refused": code}))
            after = files_of(self.state)
            self.assertEqual(({name for name in before if before[name] != after.get(name)}, set(after) - set(before) - {updater.LOCK, care.REQUEST_LOCK}, self.agents), (set(), set(), []))
        look = self.looked()
        with mock.patch.object(care, "write_agent", self.look_takes):
            refused("not_ready", self.first)
            lock = updater.UpdaterLock(self.state)
            for kind in ("update", "store", "recover"):
                self.assertTrue(lock.acquire(kind))
                refused("busy")
                lock.release()
            with release._alone(self.folder, 0):
                refused("busy")         # a look builds the package now
            (self.state / updater.MARKER).write_text("u1")
            refused("update_incomplete")
            (self.state / updater.MARKER).unlink()
            self.work["graph"] = True
            refused("graph_running")
            self.work["graph"] = False
            with mock.patch.object(care, "make_app", return_value=None):
                refused("app_failed")
            with mock.patch.object(self, "_label", side_effect=updater.StepFailed("launch_label_unknown")):
                refused("launch_label_unknown")
            for hand in (True, None):
                care.write(self.folder, release.LOOK, {**look, "ready": {**look["ready"], "byHand": hand}})
                refused("by_hand")
            care.write(self.folder, release.LOOK, look)
            bundle = (self.package / "code.bundle").read_bytes()
            (self.package / "code.bundle").write_bytes(bundle[:-1])
            refused("not_ready")
            (self.package / "code.bundle").write_bytes(bundle)
            git(self.config.clone, "commit", "-q", "--allow-empty", "-m", "another version was installed since")
            refused("not_ready")
            git(self.config.clone, "checkout", "-q", "--detach", self.first)
            self.write(care.UPDATE, {"id": "u1", "at": care.stamp(NOW - 60), "commit": self.second})
            (self.state / "updates" / "u1").mkdir(parents=True)
            refused("busy")             # pressed in another tab a minute ago, and taken
            self.write(care.UPDATE_ANSWER, {"id": "u1", "at": care.stamp(NOW), "reason": "graph_running"})
            for name in ("generation.json", "setup.json"):
                kept = (self.state / name).read_bytes()
                (self.state / name).unlink()
                refused("not_set_up")
                (self.state / name).write_bytes(kept)
            self.assertEqual(self.main("install", self.second)[0], 0)       # that press has its answer: it does not hold the next one back

    def test_an_app_that_does_not_say_is_left_to_the_update(self):
        with mock.patch.object(self, "work", None), mock.patch.object(care, "write_agent", self.look_takes):
            self.assertEqual(self.main("install", self.second)[0], 0)

    def test_other_words(self):
        for words in ((), ("look", "now"), ("install",), ("install", "a", "b"), ("undo",)):
            out = io.StringIO()
            with redirect_stdout(out), mock.patch.object(updater, "configure_log"):
                self.assertEqual(updater.main(["release", *words, "--clone", str(self.config.clone), "--state", str(self.state)]), 2)
            self.assertTrue(out.getvalue().startswith("The command does not know the words"))
        self.assertFalse((self.home / "Knowledge OS").exists())


PROGRAM = """
import os, subprocess, sys
real, told = subprocess.run, open(os.environ["HOME"] + "/ran", "a", buffering=1)

def program(command, **given):          # in place of macOS's own programs, git not among them
    command = [str(part) for part in command]
    if "launchctl" not in command[0]:
        return real(command, **given)
    told.write(" ".join(command) + "\\n")
    return real(["/bin/sh", "-c", "echo noise; echo noise >&2"], **given)

subprocess.run = program
import care, release, updater
care.app_whole, care.KICK_S, care.at_work = (lambda app: True), 0.2, (lambda *given: None)
release.CURL, release.REMOTE = os.environ["CURL"], os.environ["REMOTE"]
sys.exit(updater.main(sys.argv[1:]))
"""


class Program(GitHub):
    """The program itself, as the page's server starts it: a group of its own, the bare environment, one line."""

    def start(self, *words):
        environment = {"HOME": str(self.home), "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "PYTHONUTF8": "1", "LC_ALL": "en_US.UTF-8", "CURL": release.CURL, "REMOTE": release.REMOTE,
                       "KWIZ_UPDATER_LOG": str(self.log)}
        return subprocess.Popen([sys.executable, "-B", "-c", PROGRAM, "release", *words, "--clone", str(self.config.clone), "--state", str(self.state), "--plist", str(self.plist)],
                                env=environment, cwd=HERE, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)

    def test_a_look_and_a_press(self):
        second = self.version("v1.0.3")
        self.latest("v1.0.3")
        with self.start("look") as look:
            printed, errors = look.communicate(timeout=120)
        self.assertEqual((look.returncode, json.loads(printed)["ready"], printed.count(b"\n"), errors), (0, "v1.0.3", 1, b""))
        with self.start("install", second) as press:
            asked = json.loads(press.stdout.readline())
            self.assertEqual(asked["id"], self.read(care.UPDATE)["id"])
            self.assertEqual(press.stdout.read(), b"")                  # the end of the output, although the program goes on
            ran, end = self.home / "ran", time.monotonic() + 60
            while "kickstart" not in ran.read_text():
                self.assertLess(time.monotonic(), end, "nothing more came of the program")
                PAUSE(0.05)
            self.assertIsNone(press.poll())
            os.unlink(self.state / care.UPDATE)
            self.assertEqual(press.wait(timeout=60), 0)
        for block in ("RELEASE_LOOKED", "UPDATE_ASKED", "AGENT_LOADED"):
            self.assertIn(block, self.log.read_text())


if __name__ == "__main__":
    unittest.main()
