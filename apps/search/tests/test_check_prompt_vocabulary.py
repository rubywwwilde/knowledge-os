"""Every basis value and mark the check prompt names exists in the graph's vocabulary (it once named `basis=inferred`, which never exists)."""
import re
from pathlib import Path

from kos_search.answer import CHECK_PROMPT

SRC = Path(__file__).resolve().parents[2]


def graph_sources():
    files = [SRC / "graph/src/kos_graph/extraction/evidence.py", SRC / "graph/src/kos_graph/extraction/linklook.py",
             SRC / "search/src/kos_search/graph.py"]
    return "\n".join(f.read_text(encoding="utf-8") for f in files)


def test_every_name_the_graph_fact_rules_use_is_a_name_the_graph_writes():
    text, section = graph_sources(), CHECK_PROMPT[CHECK_PROMPT.index("Graph facts."):CHECK_PROMPT.index("Marks.")]
    names = set(re.findall(r"\b[a-z]+(?:_[a-z]+)+\b", section))
    assert {"identity_unresolved", "year_inferred", "date_conflict"} <= names
    for name in names:
        assert f'"{name}"' in text, name


def test_the_basis_values_the_rules_name_are_the_ones_the_graph_writes():
    section = CHECK_PROMPT[CHECK_PROMPT.index("Graph facts."):CHECK_PROMPT.index("Marks.")]
    basis_lines = " ".join(line for line in (SRC / "graph/src/kos_graph/extraction/evidence.py").read_text(encoding="utf-8").splitlines()
                           if re.match(r"\s*basis = ", line))
    written = set(re.findall(r'"(\w+)"', basis_lines))
    named = set(re.findall(r"basis `(\w+)`(?: or `(\w+)`)?", section))
    values = {v for pair in named for v in pair if v}
    assert values and values <= written
    assert "inferred" not in re.findall(r"basis\s*=\s*(\w+)", section)
