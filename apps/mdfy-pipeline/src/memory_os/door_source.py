"""Read-only source validation and streamed hashing for Door admission and take-in."""

import errno
import hashlib
import os
import stat
import sys
from collections.abc import Callable
from pathlib import Path
from subprocess import DEVNULL, PIPE, Popen, TimeoutExpired
from threading import Thread
from time import monotonic

from .converters.text import TextConversionError, convert_text
from .reader import MAX_SOURCE_BYTES, _identity
from .routes import FORMATS, classify, signature_size

MAX_MEDIA_BYTES = 2 * 1024**3
MAX_NON_MEDIA_BYTES = MAX_MEDIA_BYTES
TAKE_MEDIA_SECONDS = 120
_MEDIA_HASH_PROGRAM = r"""
import hashlib
import os
import sys
import threading

fd, remaining, prefix_size, parent = map(int, sys.argv[1:])

def watch_parent():
    heartbeat = threading.Event()
    while os.getppid() == parent:
        heartbeat.wait(0.1)
    os._exit(2)

threading.Thread(target=watch_parent, daemon=True).start()
try:
    digest = hashlib.sha256()
    prefix = bytearray()
    while remaining:
        data = os.read(fd, min(remaining, 1024 * 1024))
        if not data:
            sys.exit(3)
        remaining -= len(data)
        if len(prefix) < prefix_size:
            prefix.extend(data[:prefix_size - len(prefix)])
        digest.update(data)
    if os.read(fd, 1):
        sys.exit(3)
    sys.stdout.buffer.write(digest.digest() + prefix)
except OSError:
    sys.exit(4)
"""


class SourceRefusal(Exception):
    """A stable reason for refusing to admit a source path."""


def _path_info(path: str, instance: Path) -> os.stat_result:
    # A parent may be an alias, while the named file itself must be regular.
    if stat.S_ISLNK((info := os.lstat(path)).st_mode):
        raise SourceRefusal("symlink")
    if not stat.S_ISREG(info.st_mode):
        raise SourceRefusal("not_a_file")
    if Path(path).resolve(strict=True).is_relative_to(instance):
        raise SourceRefusal("inside_instance")
    return info


def _source_info(path: str, instance: Path) -> os.stat_result:
    if not os.path.isabs(path):
        raise SourceRefusal("path_not_absolute")
    try:
        return _path_info(path, instance)
    except OSError as error:
        if error.errno in (errno.ENOENT, errno.ENOTDIR):
            raise SourceRefusal("not_found") from error
        raise SourceRefusal("unreadable") from error


def check_media_source(path: str, instance: Path) -> int:
    """Check a media placement without reading encoded bytes."""
    info = _source_info(path, instance)
    if info.st_size > MAX_MEDIA_BYTES:
        raise SourceRefusal("media_limit")
    return info.st_size


def check_document_source(path: str, instance: Path) -> int:
    """Check a document placement without reading its bytes."""
    info = _source_info(path, instance)
    if info.st_size > MAX_NON_MEDIA_BYTES:
        raise SourceRefusal("source_limit")
    return info.st_size


class MediaHashLane:
    """Keep the worker responsive even if a regular-file read stalls in the kernel."""

    def __init__(self):
        self.process: Popen | None = None

    def hash(self, fd: int, size: int, deadline: float, cancelled: Callable[[], bool]) -> tuple[str, bytes]:
        prefix_size = signature_size()
        if (cancelled() or monotonic() >= deadline or
                (self.process is not None and self.process.poll() is None)):
            raise SourceRefusal("media_timeout")
        process = self.process = Popen(
            [sys.executable, "-I", "-S", "-B", "-c", _MEDIA_HASH_PROGRAM,
             str(fd), str(size), str(prefix_size), str(os.getpid())],
            stdin=DEVNULL, stdout=PIPE, stderr=DEVNULL, env={}, pass_fds=(fd,),
        )
        try:
            while True:
                remaining = deadline - monotonic()
                if remaining <= 0 or cancelled():
                    raise SourceRefusal("media_timeout")
                try:
                    output, _ = process.communicate(timeout=min(remaining, 0.1))
                    break
                except TimeoutExpired:
                    continue
            if process.returncode == 3:
                raise SourceRefusal("changed_during_read")
            if process.returncode or len(output) != 32 + min(size, prefix_size):
                raise SourceRefusal("unreadable")
            return output[:32].hex(), output[32:]
        finally:
            if process.poll() is None:
                process.kill()
                # An uninterruptible kernel wait can defer delivery of SIGKILL.
                # Keep this lane occupied until exit so a stuck file cannot create
                # an arbitrary number of children or block the worker.
                Thread(target=process.wait, name="media-hash-reaper", daemon=True).start()
            process.stdout.close()


def hash_source(path: str, instance: Path, event, *, expected_sha256: str | None = None,
                recognize_text: bool = False, hint: str | None = None, media_deadline: float | None = None,
                cancelled: Callable[[], bool] = lambda: False,
                media_hash_lane: MediaHashLane | None = None) -> tuple[str, str]:
    """Stream the digest once, keeping only a signature for media admission."""
    def check_deadline() -> None:
        if media_deadline is not None and (monotonic() >= media_deadline or cancelled()):
            raise SourceRefusal("media_timeout")

    check_deadline()
    named = _source_info(path, instance)
    if media_deadline is not None and named.st_size > MAX_MEDIA_BYTES:
        raise SourceRefusal("media_limit")
    if media_deadline is None and named.st_size > MAX_NON_MEDIA_BYTES:
        # A file this large would be hashed whole inside one request: refuse it before reading a byte.
        raise SourceRefusal("source_limit")
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError as error:
        if error.errno in (errno.ENOENT, errno.ENOTDIR):
            raise SourceRefusal("not_found") from error
        if error.errno == errno.ELOOP:
            raise SourceRefusal("symlink") from error
        raise SourceRefusal("unreadable") from error

    try:
        opened = os.fstat(fd)
        if _identity(named) != _identity(opened):
            raise SourceRefusal("changed_during_read")
        event(8, "SOURCE_OPENED", size_bytes=opened.st_size)
        if media_deadline is not None:
            lane = media_hash_lane if media_hash_lane is not None else MediaHashLane()
            verified, signature = lane.hash(fd, opened.st_size, media_deadline, cancelled)
            remaining, trailing, candidate = 0, b"", None
        else:
            verified, signature, remaining, trailing, candidate = _hash_document_fd(fd, opened.st_size, recognize_text, cancelled)
        check_deadline()
        event(8, "SOURCE_READ", bytes_read=opened.st_size - remaining)
        try:
            current = _path_info(path, instance)
        except (OSError, SourceRefusal) as error:
            raise SourceRefusal("changed_during_read") from error
        if remaining or trailing or _identity(opened) != _identity(current) or _identity(opened) != _identity(os.fstat(fd)):
            raise SourceRefusal("changed_during_read")
        check_deadline()
        event(9, "SOURCE_VERIFIED", sha256=verified)
        kind = classify(signature)
        if expected_sha256 is None or verified != expected_sha256 or kind == "pdf" or hint is None:
            return verified, kind
        if media_deadline is not None:
            return verified, "media"
        if hint in FORMATS:
            return verified, hint
        if not recognize_text:
            return verified, "text"
        if candidate is None:
            event(9, "PROMOTION_REFUSED", reason="source_limit")
            return verified, "unknown"
        try:
            convert_text(bytes(candidate), verified)
        except TextConversionError as error:
            event(9, "PROMOTION_REFUSED", reason=str(error), error_class=type(error).__name__)
            return verified, "unknown"
        # Recognition can take longer than hashing. Check identity again before admitting it.
        try:
            current = _path_info(path, instance)
        except (OSError, SourceRefusal) as error:
            raise SourceRefusal("changed_during_read") from error
        if _identity(opened) != _identity(current) or _identity(opened) != _identity(os.fstat(fd)):
            raise SourceRefusal("changed_during_read")
        event(9, "PROMOTION_VERIFIED", sha256=verified)
        return verified, "text"
    except OSError as error:
        raise SourceRefusal("unreadable") from error
    finally:
        os.close(fd)


def _hash_document_fd(fd: int, size: int, recognize_text: bool, cancelled: Callable[[], bool]):
    digest = hashlib.sha256()
    remaining = size
    signature = b""
    prefix_size = signature_size()
    candidate = bytearray() if recognize_text and remaining <= MAX_SOURCE_BYTES else None
    with os.fdopen(fd, "rb", closefd=False) as source:
        while remaining:
            if cancelled():
                raise SourceRefusal("stopping")
            chunk = source.read(min(remaining, 1024 * 1024))
            if not chunk:
                break
            if len(signature) < prefix_size:
                signature += chunk[:prefix_size - len(signature)]
            if candidate is not None:
                candidate.extend(chunk)
            remaining -= len(chunk)
            digest.update(chunk)
        trailing = source.read(1)
    return digest.hexdigest(), signature, remaining, trailing, candidate
