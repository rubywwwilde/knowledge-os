"""Read a bounded source for a Docling base, bound to the digest and the file's identity."""

import hashlib
import os
import stat

from ..reader import SourceError, _identity, check_source_identity


def read_verified_input(path, digest, limit, *, limit_reason="source_changed"):
    """Read a bounded source without following symlinks or accepting a changed version."""
    try:
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode):
                raise SourceError("source_changed")
            if info.st_size > limit:
                raise SourceError(limit_reason)
            content = stream.read(limit + 1)
            identity = _identity(info)
            if (len(content) != info.st_size or hashlib.sha256(content).hexdigest() != digest
                    or _identity(os.fstat(stream.fileno())) != identity):
                raise SourceError("source_changed")
            check_source_identity(path, identity)
    except FileNotFoundError:
        raise SourceError("source_missing") from None
    except OSError:
        raise SourceError("source_unreadable") from None
    return content, identity
