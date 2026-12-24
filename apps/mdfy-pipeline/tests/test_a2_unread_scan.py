"""SPEC-327 B2: a picture with no text that the page model could not be asked about is not "no text": it is read when the model is back.
SPEC-117 part 4 and SPEC-118 part 4 count a full-page scan or a frame with no text as `no_ocr`; that stays for every reason but an outage."""

from types import SimpleNamespace

import pytest

from memory_os.converters import docling_comparison, docling_image_trial
from memory_os.not_run import collecting
from memory_os.page_gate import OUTAGE, SETTINGS


@pytest.mark.parametrize("reason", sorted(OUTAGE) + ["model_refused", "model_abstained", "egress_not_allowed"])
def test_an_outage_is_kept_as_the_reason_of_a_scan_or_a_frame_with_no_text(reason):
    counted = reason if reason in OUTAGE | SETTINGS else "no_ocr"      # a setting too: nobody has looked at it (SPEC-339)
    with collecting() as noted:
        docling_comparison.note_unread_crops(SimpleNamespace(default=True), "pdf", {1: reason}, {1, 2})
    assert dict(noted) == ({counted: 1, "no_ocr": 1} if counted != "no_ocr" else {"no_ocr": 2})
    ledger = [{"picture": 1, "mode": "scan", "outcome": reason}]
    with collecting() as noted:
        docling_image_trial.note_unread_pictures([1, 2], {}, ledger, no_text={1, 2})
    assert dict(noted) == ({counted: 1, "no_ocr": 1} if counted != "no_ocr" else {"no_ocr": 2})
