"""Local MCP grants. Files may move between calls, not during an operation."""
from __future__ import annotations

import os
import stat
from pathlib import Path

import gm


class Denied(Exception):
    """Only fixed, non-sensitive reason codes go in the trace."""


def identity(path: Path) -> tuple[int, int]:
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode):
        raise Denied("expected_directory")
    return info.st_dev, info.st_ino


def real_directory(path: Path) -> tuple[int, int]:
    if path.anchor != "/" or ".." in path.parts:
        raise Denied("absolute_directory_required")
    for parent in reversed(path.parents):
        identity(parent)
    return identity(path)


def entries(root: Path):
    """Visit real entries without probing even the type of a link's target."""
    pending = [root]
    while pending:
        with os.scandir(pending.pop()) as children:
            for item in children:
                yield item
                if item.is_dir(follow_symlinks=False):
                    pending.append(item.path)


class Grants:
    def __init__(self, read: list[str], write: list[str], source: bool):
        self.write = set(map(Path, write))
        self.roots = {p: real_directory(p) for p in self.write.union(map(Path, read))}
        if not self.roots:
            raise Denied("missing_grants")
        # Reserve both names even when source operations are disabled. No
        # need to look for a sibling skeleton in an installed project.
        self.protected = {Path(str(p).casefold()) for p in (gm.HERE, gm.SKELETON)}
        self.original = {gm.HERE: identity(gm.HERE)}
        if source:
            self.original[gm.SKELETON] = real_directory(gm.SKELETON)

    def check(self, path: Path, write: bool = False) -> Path:
        """Check membership lexically *before* any filesystem query.

        For a document link allow '..' inside a grant only after checking
        each earlier component. Normalising link/../file first is unsafe.
        """
        matches = [p for p in self.roots if path.is_relative_to(p) and (not write or p in self.write)]
        if not matches:
            raise Denied("write_grant_required" if write else "read_grant_required")
        root = min(matches, key=lambda p: len(p.parts))
        if real_directory(root) != self.roots[root]:
            raise Denied("grant_replaced")
        if write:
            if any(part.casefold() == ".git" for part in path.parts):
                raise Denied("git_metadata")
            if any(Path(str(path).casefold()).is_relative_to(p) for p in self.protected):
                raise Denied("protected_installation")
        current = root
        for part in path.relative_to(root).parts:
            if part == "..":
                if current == root:
                    raise Denied("link_outside_grant")
                current = current.parent
                continue
            current /= part
            try:
                info = current.lstat()
            except (FileNotFoundError, NotADirectoryError):
                continue
            if stat.S_ISLNK(info.st_mode):
                raise Denied("symbolic_link")
            if not (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode)):
                raise Denied("special_file")
            if write and (info.st_dev, info.st_ino) in self.original.values():
                raise Denied("protected_installation")
        return path

    def documents(self, root: Path) -> None:
        # Fixed names and recursive glob candidates read by gm.run_check.
        # Data-dependent map paths and decoded links use check at lookup.
        for rel in (*gm.REQUIRED_FILES, *gm.REQUIRED_DIRS, gm.MAP_FILE, "README.md", "docs/specs"):
            self.check(root / rel)
        for name in ("docs", "tasks", "methodology"):
            folder = self.check(root / name)
            if folder.is_dir():
                for item in entries(folder):
                    if name == "methodology" or item.name.endswith(".md"):
                        if not item.is_dir(follow_symlinks=False) and not item.is_file(follow_symlinks=False):
                            raise Denied("unsafe_document")

    def project_write(self, path: Path, sync: bool) -> None:
        for install, original in self.original.items():
            if real_directory(install) != original:
                raise Denied("installation_replaced")
            if any(item.is_symlink() or item.name.casefold() == ".git" for item in entries(install)):
                raise Denied("unsafe_installation")
        copy = path / "methodology"
        if any(p.is_relative_to(Path(str(copy).casefold())) for p in self.protected):
            raise Denied("protected_installation")
        if sync:
            self.check(path / "AGENTS.md")
            self.check(copy / "VERSION", write=True)
            if copy.is_dir() and any(item.name.casefold() == ".git" for item in entries(copy)):
                raise Denied("git_metadata")

    def git_environment(self, path: Path) -> dict:
        """Pin Git to an ordinary fully granted work tree or skip it.

        A gitfile, common directory or alternate object store could lead
        elsewhere. Do not ask Git to discover an enclosing repository.
        """
        try:
            for folder in (path, *path.parents):
                if not any(folder.is_relative_to(root) for root in self.roots):
                    break
                metadata = folder / ".git"
                if not os.path.lexists(metadata):
                    continue
                identity(metadata)
                if any(item.is_symlink() for item in entries(metadata)):
                    return {}
                if any((metadata / name).exists() for name in ("commondir", "objects/info/alternates")):
                    return {}
                env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
                return dict(env, GIT_DIR=str(metadata), GIT_WORK_TREE=str(folder), GIT_NO_LAZY_FETCH="1")
        except (Denied, OSError):
            pass
        return {}
