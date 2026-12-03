"""A stable digest of what a reader returns for a note, so that earlier notes can be shown to read as before."""

import dataclasses
import json
from hashlib import sha256


def normal(value):
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return normal(dataclasses.asdict(value))
    if isinstance(value, (bytes, bytearray)):
        return "bytes:" + sha256(bytes(value)).hexdigest()
    if isinstance(value, dict):
        return {str(key): normal(item) for key, item in sorted(value.items(), key=lambda pair: str(pair[0]))}
    if isinstance(value, (list, tuple)):
        return [normal(item) for item in value]
    if isinstance(value, (set, frozenset)):
        return sorted((normal(item) for item in value), key=json.dumps)
    return value


def digest(value):
    return sha256(json.dumps(normal(value), sort_keys=True, ensure_ascii=False).encode()).hexdigest()
