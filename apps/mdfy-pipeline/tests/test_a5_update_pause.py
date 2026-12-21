"""SPEC-324 B5: while the updater's marker stands, the worker starts no unit; removing it releases the work."""
from memory_os import door


def test_the_marker_named_by_the_launcher_pauses_the_worker(monkeypatch, tmp_path):
    marker = tmp_path / "intake-paused"
    monkeypatch.setenv("MEMORY_OS_PAUSE_FILE", str(marker))
    assert door._update_paused() is False
    marker.touch()
    assert door._update_paused() is True
    marker.unlink()
    assert door._update_paused() is False


def test_no_marker_named_means_no_pause(monkeypatch):
    monkeypatch.delenv("MEMORY_OS_PAUSE_FILE", raising=False)
    assert door._update_paused() is False
