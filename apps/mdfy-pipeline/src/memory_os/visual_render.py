"""Render a checked picture structure as Markdown: a Mermaid flowchart, a table or prose.

Shared by the picture formats. Ids, order and escaping are fixed here, never by the model.
"""

import re

from .markdown_escape import escape_block, escape_inline

ESCAPES = str.maketrans({'"': "#quot;", "#": "#35;", "<": "#lt;", ">": "#gt;", "`": "#96;", "%": "#37;", "$": "#36;"})
ARROWS = {"forward": "-->", "both": "<-->", "none": "---"}


def _flat(text: str) -> str:
    return " ".join(text.split())


def _label(text: str) -> str:
    return _flat(text).translate(ESCAPES)


def render_flowchart(nodes: list, edges: list) -> str:
    """nodes: {id, label, group}; edges: {from, to, label, direction}. Returns the fenced mermaid block."""
    ident = {node["id"]: f"n{number}" for number, node in enumerate(nodes, 1)}
    lines = ["flowchart TD"]
    for node in nodes:
        if not node["group"]:
            lines.append(f'  {ident[node["id"]]}["{_label(node["label"])}"]')
    groups = []
    for node in nodes:
        if node["group"] and node["group"] not in groups:
            groups.append(node["group"])
    for number, group in enumerate(groups, 1):
        lines.append(f'  subgraph g{number}["{_label(group)}"]')
        lines += [f'    {ident[node["id"]]}["{_label(node["label"])}"]' for node in nodes if node["group"] == group]
        lines.append("  end")
    for edge in edges:
        mark = f'|"{_label(edge["label"])}"|' if _flat(edge["label"]) else ""
        lines.append(f'  {ident[edge["from"]]} {ARROWS[edge["direction"]]}{mark} {ident[edge["to"]]}')
    return "```mermaid\n" + "\n".join(lines) + "\n```"


def _table(header: list, rows: list, escape: bool) -> str:
    """Cells are flattened to one line. With `escape` they are placed inert; the code-written header words
    `Category`, `No.`, `Name`, `Drawn` and `Series K` are safe either way."""
    def cell(text):
        text = _flat(text)
        return escape_inline(text) if escape else text

    lines = ["| " + " | ".join(cell(h) for h in header) + " |", "|" + "---|" * len(header)]
    lines += ["| " + " | ".join(cell(c) for c in row) + " |" for row in rows]
    return "\n".join(lines)


def _number_key(number: str):
    match = re.fullmatch(r"([0-9]+)(.*)", number)
    return (0, int(match.group(1)), match.group(2)) if match else (1, 0, number)


def callout_rows(callouts: list) -> list:
    return sorted(callouts, key=lambda row: _number_key(row["number"]))


def render_block(checked, *, escape: bool = False) -> str:
    """The block shown under `### Visual content (picture N)`; empty for kind `text`.

    Without `escape` the model text is raw (the stored form); with it, it is escaped for the body.
    """
    block = escape_block if escape else (lambda text: text)
    if checked.view == "none":
        return ""
    if checked.view == "prose":
        return block(checked.prose.strip())
    if checked.view == "diagram":
        body = render_flowchart(checked.nodes, checked.edges)
    elif checked.view == "callouts":
        body = _table(["No.", "Name", "Drawn"], [[row["number"], row["name"], "yes" if row["drawn"] else "no"]
                                                   for row in callout_rows(checked.callouts)], escape)
    else:
        names = [f'{series["name"]} ({checked.unit})' if checked.unit else series["name"] for series in checked.series]
        body = _table(["Category", *names], [[category, *[series["values"][i] for series in checked.series]]
                                              for i, category in enumerate(checked.categories)], escape)
    summary = block(_flat(checked.summary))
    return f"{summary}\n\n{body}" if summary else body


_NODE = re.compile(r'(?P<indent> +)(?P<id>n[0-9]+)\["(?P<label>(?:[^"#<>`%$\r\n]|#(?:quot|lt|gt|35|36|37|96);)*)"\]')
_GROUP = re.compile(r'  subgraph (?P<id>g[0-9]+)\["(?P<label>(?:[^"#<>`%$\r\n]|#(?:quot|lt|gt|35|36|37|96);)*)"\]')
_EDGE = re.compile(r'  (?P<a>n[0-9]+) (?:-->|<-->|---)(?:\|"(?:[^"#<>`%$\r\n]|#(?:quot|lt|gt|35|36|37|96);)+"\|)? (?P<b>n[0-9]+)')


def validate_flowchart(block: str) -> None:
    """A structural validator of the emitted Mermaid subset. Raises ValueError on any departure."""
    lines = block.split("\n")
    if len(lines) < 4 or lines[0] != "```mermaid" or lines[-1] != "```" or lines[1] != "flowchart TD":
        raise ValueError("flowchart frame")
    defined, edges, group, groups = set(), 0, False, set()
    for line in lines[2:-1]:
        if group and line == "  end":
            group = False
        elif found := _GROUP.fullmatch(line):
            if group or found["id"] in groups:
                raise ValueError("subgraph")
            group = True
            groups.add(found["id"])
        elif found := _NODE.fullmatch(line):
            if len(found["indent"]) != (4 if group else 2) or found["id"] in defined:
                raise ValueError("node")
            defined.add(found["id"])
        elif found := _EDGE.fullmatch(line):
            if found["a"] not in defined or found["b"] not in defined or group:
                raise ValueError("edge")
            edges += 1
        else:
            raise ValueError("line")
    if group or not defined:
        raise ValueError("unclosed")
