"""A number or a code broken at the end of a printed line keeps its hyphen, and a word divided there is still joined.

The tests run Docling's own code in the pinned interpreter of `MEMORY_OS_T325_PYTHON`, and one small invented PDF through the
real local worker; they skip without it. No model is called."""

import json
import re
import subprocess

import test_docling_holds_a10 as a10
from memory_os.converters import docling_structured_child as child
from test_scan_text import converted, pdf

LINES = [
    (["we ordered 12-", "14 barrels"], "we ordered 12-14 barrels"),                              # a quantity
    (["the plan for 2026-", "2027 is ready"], "the plan for 2026-2027 is ready"),                # years
    (["call 555-", "01-", "23 at noon"], "call 555-01-23 at noon"),                              # a phone number, broken twice
    (["call (701)-", "555-01-23"], "call (701)-555-01-23"),
    (["from 2026-12-", "28 on"], "from 2026-12-28 on"),                                          # a date
    (["the lamp A-", "14 is new"], "the lamp A-14 is new"),                                      # an article code
    (["5-", "летний план"], "5-летний план"),
    (["the lan-", "terns and the bar-", "rels"], "the lanterns and the barrels"),                # divided words
    (["кладов-", "щик проверил"], "кладовщик проверил"),
    (["open from 10:00 -", "18:00 daily"], "open from 10:00 - 18:00 daily"),                     # a dash between spaces divides no word
    (["25 -", "30 фонарей"], "25 - 30 фонарей"),
    (["the ropes -", "the keeper has them"], "the ropes - the keeper has them"),
    (["за I-", "II кварталы"], "за I-II кварталы"),                                              # Roman numerals
    (["the XIX-", "XX centuries"], "the XIX-XX centuries"),
    (["the MIX-", "ture and the CIVIL-", "ian"], "the MIXture and the CIVILian"),
    (["12 barrels", "14 lamps", "-"], "12 barrels 14 lamps -"),
]
JOIN = r"""
import importlib.util, json, sys
from docling.models.stages.page_assemble.page_assemble_model import PageAssembleModel
spec = importlib.util.spec_from_file_location("child", sys.argv[1]); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
m.keep_hyphens_of_numbers()
print(json.dumps([PageAssembleModel.sanitize_text(None, lines) for lines in json.loads(sys.stdin.read())]))
"""


@a10.needs_worker
def test_a_hyphen_beside_a_digit_is_not_the_division_of_a_word():
    reply = subprocess.run([a10.PYTHON, "-I", "-c", JOIN, child.__file__], input=json.dumps([lines for lines, _ in LINES]),
                           capture_output=True, text=True, timeout=300)
    assert reply.returncode == 0, reply.stderr[-400:]
    assert json.loads(reply.stdout.strip().splitlines()[-1]) == [text for _, text in LINES]


@a10.needs_worker
def test_the_numbers_of_a_printed_page_are_the_ones_it_has(tmp_path, monkeypatch):
    paragraphs = [("The keeper of the northern shed asked for a delivery of 12-", "14 barrels of water before the end of the week."),
                  ("The plan of the works in the harbour for the years 2026-", "2027 was signed by the whole council of the port."),
                  ("The office of the willow quay answers every day at 555-01-", "23 and writes the questions down in the ledger."),
                  ("The new lamps of the pier will be lit for the first time on 2026-12-", "28 when the last of the timber carts has left."),
                  ("The lantern above the door of the shed has the number A-", "14 and is cleaned by the keeper every morning."),
                  ("The shed on the northern pier is open to the crew from 10:00 -", "18:00 on every day of the week but the last one."),
                  ("The council of the port read the report for the quarters I-", "II and asked the keeper for the one that follows."),
                  ("The crew counted the ropes, the fenders and the lan-", "terns of the pier and wrote the number in the book.")]
    lines = [(60, 780 - 70 * number - 22 * second, text) for number, pair in enumerate(paragraphs) for second, text in enumerate(pair)]
    markdown, receipt, _, _ = converted(tmp_path, pdf([(None, lines)]), monkeypatch)
    text = " ".join(re.sub(r"\\(.)", r"\1", markdown).split())
    for words in ("of 12-14 barrels", "years 2026-2027 was", "at 555-01-23 and", "on 2026-12-28 when", "number A-14 and", "from 10:00 - 18:00 on", "quarters I-II and", "the lanterns of"):
        assert words in text, words
    assert receipt["status"] == "ready"
