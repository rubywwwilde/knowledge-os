import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

from support import Child, model_path  # noqa: E402


@pytest.fixture
def child(tmp_path):
    started = []

    def make(model=None, **kwargs):
        instance = Child(tmp_path / "search", model=model, **kwargs)
        started.append(instance)
        instance.wait_ready()
        return instance

    yield make
    for instance in started:
        if instance.process.poll() is None:
            instance.stop()
