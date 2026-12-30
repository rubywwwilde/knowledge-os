"""The updates that the app finds by itself (SPEC-360): `updater.py release look` and `updater.py release install <commit>`, as the page's server
starts them. Each answers with one line of JSON. Standard library only.

- `look` asks GitHub for the latest release, fetches it into a repository of its own in `<state>/release`, and builds there the package that
  «Обновление» would need. The installed clone is only read: the updater refuses a commit that this clone holds already.
- `install` writes the person's press down for the agent of the daily copies, whose next look runs the update (`take_update` in care.py). Nothing here
  closes the app or changes the installed version.

A release is trusted as `KWIZ.command` trusts it: the latest one of the one repository, a version for a tag, on `main` there. git and curl run as
there, without the person's own settings.
"""

from __future__ import annotations

import contextlib
import fcntl
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

import care
import store_copy
import updater

LATEST = "https://api.github.com/repos/rubywwwilde/knowledge-os/releases/latest"
REMOTE = "https://github.com/rubywwwilde/knowledge-os.git"
NOTES = "https://github.com/rubywwwilde/knowledge-os/releases/tag/"
CURL = "/usr/bin/curl"
VERSION = re.compile(r"v(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)")
SHA = re.compile(r"[0-9a-f]{40}")

FOLDER, LOOK, LOOK_LOCK, REPO, PACKAGE = "release", "look.json", "look.lock", "repo.git", "package"
NEW = ".new-"               # a package that is being built. One that a cut has left goes with the next look
FETCH_LIMIT_S = 1200        # the first look may fetch some years of work; the page's server ends a look after 30 minutes
GIT_LIMIT_S = 120
PRESS_WAIT_S = 10           # a press waits so long for a look that is at work; the page's server waits a minute for the answer
HANDS_OFF_S = 900           # an update or a restore that was asked for and taken this lately may still be on its way to the updater's lock

# What the update button does not renew, by file: the text in it that names what a person puts in place by hand (docs/install.md); None: the whole file.
BY_HAND = {
    "apps/mdfy-pipeline/src/memory_os/harness_worker.py": r"^IMAGE = .*$",
    "apps/graph/src/kos_graph/harness/pins.py": r"^(?:IMAGE|ACCEPTED_RUNTIME_IMAGE) = .*$",
    "apps/mdfy-pipeline/docling-runtime/requirements.txt": None,
    "apps/mdfy-pipeline/src/memory_os/converters/docling_structured_child.py": r"^OCR_MODELS = \{.*?^\}",
    "apps/mdfy-pipeline/granite-runtime/requirements.txt": None,
    "apps/mdfy-pipeline/src/memory_os/converters/granite_child.py": r"^WEIGHTS = \{.*?^\}",
}
LOCK_FILE = re.compile(r"pnpm-lock\.yaml|apps/[^/]+/uv\.lock")
STORE_FORMS = "apps/server/src/KwizBackup.py"


def log(importance: int, block: str, **facts) -> None:
    updater.event(importance, "release", block, "-", **facts)


class Failed(Exception):
    """A look that ends without an answer, with the code for the page."""

    def __init__(self, code: str, why: str | None = None):
        super().__init__(code)
        self.code, self.why = code, why


class Broken(Exception):
    """git does not get on with the look's own repository."""


# ---- git and curl --------------------------------------------------------------------------------------------------------------

def _environment(git: str) -> dict:
    return {"HOME": str(Path.home()), "PATH": f"{os.path.dirname(git)}:/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "en_US.UTF-8", "LC_ALL": "en_US.UTF-8",
            "GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1", "GIT_NO_LAZY_FETCH": "1", "GIT_NO_REPLACE_OBJECTS": "1"}


def latest_release(git: str, lock: int) -> str:
    """The tag of the latest release: the one request to GitHub."""
    done = subprocess.run([CURL, "-q", "--silent", "--proto", "=https", "--connect-timeout", "12", "--max-time", "40", "--max-filesize", "2097152",
                           "--write-out", "%{http_code}", LATEST], cwd="/", env=_environment(git), stdin=subprocess.DEVNULL, capture_output=True,
                          timeout=60, check=False, pass_fds=(lock,))
    if done.returncode != 0:
        raise Failed("offline", f"curl_{done.returncode}")
    if done.stdout[-3:] != b"200":
        raise Failed("github", "http_" + done.stdout[-3:].decode(errors="replace"))
    return release_tag(done.stdout[:-3])


def release_tag(answer: bytes) -> str:
    try:
        said = json.loads(answer)
        if said["draft"] is False and said["prerelease"] is False and VERSION.fullmatch(said["tag_name"]):
            time.strptime(said["published_at"], "%Y-%m-%dT%H:%M:%SZ")
            return said["tag_name"]
    except (ValueError, KeyError, TypeError):
        pass
    raise Failed("metadata")


class Repository:
    """`repo.git`: what GitHub has, without what the installed clone holds already. Whatever is wrong with it, it is made anew once: the clone may
    have been cleaned up since, and then objects are gone that this one had borrowed."""

    def __init__(self, folder: Path, clone: Path, git: str, lock: int):
        self.path, self.clone, self.program, self.lock = folder / REPO, clone, git, lock

    def ask(self, *words, answers: tuple = (0,), limit: float = GIT_LIMIT_S, of: Path | None = None) -> subprocess.CompletedProcess:
        # The lock of the look goes to every git: one that outlives a look that was killed keeps the next look away from its files. With `--git-dir`
        # git takes this folder or none: for a damaged one it would look for another repository in the folders above.
        try:
            done = subprocess.run([self.program, "--no-optional-locks", "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false", "-c", "gc.auto=0",
                                   "-c", "fetch.unpackLimit=1", "-c", "http.followRedirects=false", "-c", "http.lowSpeedLimit=1000", "-c", "http.lowSpeedTime=60",
                                   *(("-C", str(of)) if of else ("--git-dir", str(self.path))), *words],
                                  env=_environment(self.program), stdin=subprocess.DEVNULL, capture_output=True, timeout=limit, check=False, pass_fds=(self.lock,))
        except subprocess.TimeoutExpired:
            raise Broken("timeout") from None
        if done.returncode not in answers:
            raise Broken(done.stderr.decode(errors="replace"))
        return done

    def _make(self) -> None:
        shutil.rmtree(self.path, ignore_errors=True)
        self.path.mkdir(parents=True)
        self.ask("init", "--quiet", "--bare", "--template=")

    def fetch(self) -> None:
        """Brings `main` and the version tags up to date: the one fetch, and a second one only after the repository was made anew."""
        for made in (False, True):
            try:
                if made or not (self.path / "HEAD").is_file():
                    self._make()
                objects = os.fsdecode(self.ask("rev-parse", "--git-path", "objects", of=self.clone).stdout).rstrip("\n")
                (self.path / "objects" / "info").mkdir(parents=True, exist_ok=True)
                (self.path / "objects" / "info" / "alternates").write_bytes(os.fsencode(os.path.abspath(os.path.join(self.clone, objects))) + b"\n")
                self.ask("fetch", "--quiet", "--prune", "--no-tags", REMOTE, "+refs/heads/main:refs/heads/main", "+refs/tags/v*:refs/tags/v*", limit=FETCH_LIMIT_S)
                self.ask("rev-list", "--objects", "--quiet", "refs/heads/main")       # a fetch does not look at what was there before
                return
            except Broken as error:
                said = str(error)
                if "requested URL returned error" in said or re.search(r"repository .* not found", said):
                    raise Failed("github", "fetch") from None
                if re.search(r"unable to access|RPC failed|early EOF|unexpected disconnect|^timeout$", said):
                    raise Failed("offline", "fetch") from None
        raise Failed("prepare_failed", "repository")

    def commit(self, tag: str) -> str | None:
        """The commit of a version tag, None when there is no such tag on `main`."""
        found = self.ask("rev-parse", "--verify", "--quiet", f"refs/tags/{tag}^{{commit}}", answers=(0, 1)).stdout.decode().strip()
        return found if SHA.fullmatch(found) and self.holds("refs/heads/main", found) else None

    def holds(self, version: str, earlier: str) -> bool:
        """Is `earlier` an ancestor of `version`? One that is not here at all is none."""
        here = self.ask("cat-file", "-e", earlier + "^{commit}", answers=(0, 1, 128)).returncode == 0
        return here and self.ask("merge-base", "--is-ancestor", earlier, version, answers=(0, 1)).returncode == 0

    def tag(self, commit: str) -> str | None:
        """The version tag of a commit; the highest one where it has several."""
        names = self.ask("for-each-ref", "--points-at", commit, "--format=%(refname:strip=2)", "refs/tags/").stdout.decode(errors="replace").split() \
            if self.ask("cat-file", "-e", commit + "^{commit}", answers=(0, 1, 128)).returncode == 0 else []
        return max((name for name in names if VERSION.fullmatch(name)), key=lambda name: [int(part) for part in name[1:].split(".")], default=None)

    def text(self, commit: str, name: str) -> str | None:
        done = self.ask("cat-file", "blob", f"{commit}:{name}", answers=(0, 128))
        return done.stdout.decode(errors="replace") if done.returncode == 0 else None

    def changed(self, before: str, after: str) -> list:
        return [os.fsdecode(name) for name in self.ask("diff-tree", "-r", "-z", "--name-only", "--no-renames", before, after).stdout.split(b"\0") if name]


# ---- the package -----------------------------------------------------------------------------------------------------------------

def by_hand(repository: Repository, before: str, after: str, changed: list) -> list:
    """What this version asks for that no button can do, by file."""
    def named(commit: str, name: str, text: str | None):
        whole = repository.text(commit, name)
        return whole if text is None or whole is None else re.findall(text, whole, re.M | re.S if "{" in text else re.M)
    return [name for name, text in BY_HAND.items() if name in changed and named(before, name, text) != named(after, name, text)]


def fits(package: Path, commit: str, prerequisite: str) -> bool:
    """Is the package whole, and does it lead from the one version to the other?"""
    try:
        manifest = updater.read_manifest(package)
        return (manifest["commit"], manifest["prerequisite"]) == (commit, prerequisite) \
            and updater.sha256_file(package / manifest["bundle"]) == manifest["bundle_sha256"]
    except (updater.Refused, OSError):
        return False


def build_package(clone: Path):
    """The installed version's own `build_package.py`. It is not in the small folder: up to 1.0.1 an update left it out there."""
    spec = importlib.util.spec_from_file_location("kwiz_build_package", clone / "apps" / "updater" / "build_package.py")
    module, kept = importlib.util.module_from_spec(spec), sys.dont_write_bytecode
    sys.dont_write_bytecode = True          # nothing is written into the clone
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = kept
    return module


def make_package(folder: Path, repository: Repository, before: str, after: str, locks: list, hand: list, minutes: int) -> None:
    """Built beside its place and moved there whole."""
    new = Path(tempfile.mkdtemp(prefix=NEW, dir=folder))
    try:
        forms = []
        for commit in (before, after):
            place = new / commit / STORE_FORMS
            place.parent.mkdir(parents=True)
            place.write_text(repository.text(commit, STORE_FORMS) or "", encoding="utf-8")
            forms.append(store_copy.named_schemas(new / commit))
        builder, kept = build_package(repository.clone), dict(os.environ)
        try:
            os.environ.clear()              # its git takes the environment of this program
            os.environ.update(_environment(repository.program))
            builder.build(repository.path, after, before, new / PACKAGE, schemas_before=forms[0], schemas_after=forms[1], image_changes=hand, lock_changes=locks,
                          rebuild_minutes=minutes)
        finally:
            os.environ.clear()
            os.environ.update(kept)
        if (folder / PACKAGE).exists():
            os.rename(folder / PACKAGE, new / "former")
        os.rename(new / PACKAGE, folder / PACKAGE)
    finally:
        shutil.rmtree(new, ignore_errors=True)


# ---- the look --------------------------------------------------------------------------------------------------------------------

@contextlib.contextmanager
def _alone(folder: Path, wait_s: float):
    """One look at a time, and none beside a press. Gives the open lock, or None when somebody has it for longer than `wait_s`."""
    folder.mkdir(parents=True, exist_ok=True)
    end = time.monotonic() + wait_s
    with open(folder / LOOK_LOCK, "a") as handle:
        while True:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= end:
                    yield None
                    return
                time.sleep(0.2)
        yield handle.fileno()


def _pressed(state: Path) -> bool:
    """May the last press still be run, or is it at work? Then nobody touches its package. One that no look has taken is not run after
    `care.REQUEST_LIVES_S`, and from then on the page says that nobody took it."""
    return care.update_pending(state, time.time(), care.REQUEST_LIVES_S if care.update_waits(state) else HANDS_OFF_S)


def _restoring(state: Path) -> bool:
    """The same for a restore that the page has asked for: the update would run first, and the restore would be given up as one that nobody took.
    One whose look was cut holds nothing back after `HANDS_OFF_S`: the next look only says how it has ended."""
    now = time.time()
    return care.restore_pending(state, now) and care.hours_since(care.read(state, care.RESTORE).get("at"), now) * 3600 <= HANDS_OFF_S


@care._failure_logged()
def look(config, say=print) -> int:
    ctx = store_copy.Context(config.state, config.clone)
    if not ctx.ready:
        care._line(say, refused="not_set_up")
        return 1
    state = Path(config.state)
    folder = state / FOLDER
    with _alone(folder, 0) as lock:
        if lock is None or updater.incomplete(config) or (updater.lock_info(state) or {}).get("kind") in ("update", "recover") or _pressed(state):
            log(9, "RELEASE_LOOKED", outcome="refused", reason="busy")
            care._line(say, refused="busy")
            return 1
        former = care.read(folder, LOOK)
        installed = store_copy.installed_commit(config.clone)
        now = {"format": 1, "checkedAt": former.get("checkedAt"), "failed": None, "installed": {"commit": installed, "tag": _known_tag(former, installed)},
               "ready": former.get("ready")}
        built = False
        try:
            for left in folder.glob(NEW + "*"):
                shutil.rmtree(left, ignore_errors=True)
            if installed is None:
                raise Failed("prepare_failed", "installed_commit")
            git = store_copy.git_program()
            if git is None:
                raise Failed("git_missing")
            tag = latest_release(git, lock)
            now["checkedAt"] = care.stamp(time.time())
            built = _get_ready(now, folder, Repository(folder, Path(config.clone), git, lock), installed, tag)
        except Failed as failure:
            now["failed"], why = failure.code, failure.why
        except Broken as error:
            now["failed"], why = "prepare_failed", "git"
        except (OSError, ValueError, KeyError, SyntaxError, AttributeError, subprocess.SubprocessError) as error:
            now["failed"], why = "prepare_failed", type(error).__name__
        if now["failed"]:
            now["ready"] = former.get("ready")
        care.write(folder, LOOK, now)
        if now["failed"]:
            log(10, "RELEASE_LOOKED", outcome="failed", reason=now["failed"], **({"why": why} if why else {}))
            care._line(say, refused=now["failed"])
            return 1
        ready = now["ready"] and now["ready"]["tag"]
        log(9, "RELEASE_LOOKED", outcome="ready" if ready else "none", latest=tag, built=built)
        care._line(say, checked=now["checkedAt"], ready=ready)
    return 0


def _known_tag(former: dict, installed: str | None) -> str | None:
    """The version tag of the installed commit as the last look knew it: that of the version before, or the one that was ready then."""
    for known in (former.get("installed"), former.get("ready")):
        if isinstance(known, dict) and known.get("commit") == installed:
            return known.get("tag")
    return None


def _get_ready(now: dict, folder: Path, repository: Repository, installed: str, tag: str) -> bool:
    """Fills in what the look has found, and gives whether it has built a package."""
    repository.fetch()
    commit = repository.commit(tag)
    if commit is None:
        raise Failed("metadata", "tag_not_on_main")
    now["installed"]["tag"] = repository.tag(installed) or now["installed"]["tag"]
    if commit == installed or not repository.holds(commit, installed):
        now["ready"] = None
        shutil.rmtree(folder / PACKAGE, ignore_errors=True)
        return False
    changed = repository.changed(installed, commit)
    locks, hand = [name for name in changed if LOCK_FILE.fullmatch(name)], by_hand(repository, installed, commit, changed)
    now["ready"] = {"tag": tag, "commit": commit, "prerequisite": installed, "notes": NOTES + tag, "minutes": 15 if locks else 5, "byHand": bool(hand)}
    if fits(folder / PACKAGE, commit, installed):
        return False
    make_package(folder, repository, installed, commit, locks, hand, now["ready"]["minutes"])
    return True


# ---- the press -------------------------------------------------------------------------------------------------------------------

@care._failure_logged()
def install(config, wanted: str, say=print) -> int:
    """The button "Update now": writes the press down, says so in one line, and sees to it that a look of the agent takes it."""
    care.outlive_server()
    state = Path(config.state)
    ctx = store_copy.Context(config.state, config.clone)
    refused = care._refusal(config, ctx)
    refused = "not_set_up" if refused == "pointer_unreadable" else refused
    if refused is None:
        with _alone(state / FOLDER, PRESS_WAIT_S) as lock:
            refused = _not_now(config, ctx, wanted) if lock is not None else "busy"
            if refused is None:
                asked = {"id": str(uuid.uuid4()), "at": care.stamp(time.time()), "commit": wanted}
                # A press that no look has taken gives way to this one: nothing is at work, and only a press loads and starts an agent that was
                # switched off. A look takes its press under this lock too.
                with care._one_by_one(state):
                    if _pressed(state) and not care.update_waits(state) or _restoring(state):
                        refused = "busy"
                    else:
                        care.write(state, care.UPDATE, asked)
    log(9, "UPDATE_ASKED", outcome="refused" if refused else "asked", **({"reason": refused} if refused else {"commit": wanted[:12]}))
    if refused:
        care._line(say, refused=refused)
        return 1
    service = care._service(care._label(config))
    care._line(say, id=asked["id"])
    care._let_go()
    care._see_it_taken(config, service, lambda: care.read(state, care.UPDATE).get("id") != asked["id"] or not care.update_waits(state))
    return 0


def _not_now(config, ctx, wanted: str) -> str | None:
    """What stands against the press, as a code."""
    state = Path(config.state)
    if updater.lock_info(state) is not None:
        return "busy"
    if updater.incomplete(config):
        return "update_incomplete"
    ready, installed = care.read(state / FOLDER, LOOK).get("ready"), store_copy.installed_commit(config.clone)
    if not isinstance(ready, dict) or (ready.get("commit"), ready.get("prerequisite")) != (wanted, installed) or not fits(state / FOLDER / PACKAGE, wanted, installed):
        return "not_ready"
    if ready.get("byHand") is not False:
        return "by_hand"
    if care.make_app() is None:
        return "app_failed"
    work = care.at_work(config, ctx.roots, 0)       # an app that does not say is asked again by the update, right before it is closed
    return "graph_running" if work and work["graph"] else None
