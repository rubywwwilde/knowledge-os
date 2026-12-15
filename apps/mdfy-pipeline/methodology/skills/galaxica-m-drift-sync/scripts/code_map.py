#!/usr/bin/env python3
"""Inventory a Python package's source tree and static imports.

Reads one named package directory with the standard library only. No project code is
imported or executed, no network is touched and nothing is written unless a report
path is requested.

    python3 code_map.py src/my_package --matrix
    python3 code_map.py src/my_package --slice-group features --focus features/delivery
    python3 code_map.py src/my_package --md reports/code-map.md --json /tmp/map.json

Coupling strength on an edge is "refs", a lexical estimate of references in the
consumer module to the names it imported from the provider. "symbols" counts the
distinct imported names and "modules" the distinct module pairs behind a slice edge.
Slice edges aggregate module edges; intra-slice edges are counted as cohesion and
are not drawn as dependencies.
"""

from __future__ import annotations

import argparse
import ast
import json
import keyword
import os
import subprocess
import symtable
import sys
import tempfile
import tokenize
import uuid
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

FENCE = chr(96) * 3
METHOD = (
    "Import edges are explicit static imports. Refs estimate lexical uses of imported names. "
    "Rebinding and class scopes can affect attribution. Dynamic imports, runtime dispatch, "
    "implicit initializers and re-export targets are outside this inventory."
)


class InventoryError(Exception):
    def __init__(self, reason: str, item: str, original: Exception | None = None):
        super().__init__(reason)
        self.reason = reason
        self.item = item
        self.original = original


def event(run: str, importance: int, block: str, **facts: str | int) -> None:
    fields = " ".join(f"{key}={json.dumps(value)}" for key, value in facts.items())
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    print(f"{now} [IMP:{importance}][main][{block}] run={run} {fields}".rstrip(), file=sys.stderr)


# --------------------------------------------------------------------------- model


@dataclass
class Entry:
    """One Python file: identity, size and the imports found in its AST."""

    name: str
    path: Path
    rel: Path
    slice_name: str
    is_package: bool
    loc: int
    code_loc: int
    names: Counter = field(default_factory=Counter)
    bindings: list[tuple[str, str, str | None, int]] = field(default_factory=list)
    externals: list[str] = field(default_factory=list)
    external_bindings: set[tuple[str, int]] = field(default_factory=set)


@dataclass
class SliceStats:
    name: str
    files: int = 0
    loc: int = 0
    code_loc: int = 0
    out_refs: int = 0
    in_refs: int = 0
    internal_refs: int = 0
    out_partners: set[str] = field(default_factory=set)
    in_partners: set[str] = field(default_factory=set)

    @property
    def instability(self) -> float:
        total = len(self.out_partners) + len(self.in_partners)
        return 0.0 if total == 0 else len(self.out_partners) / total

    @property
    def cohesion(self) -> float:
        total = self.out_refs + self.internal_refs
        return 0.0 if total == 0 else self.internal_refs / total


# ------------------------------------------------------------------------- parsing


def count_lines(text: str) -> tuple[int, int]:
    lines = text.splitlines()
    code = sum(1 for line in lines if line.strip() and not line.lstrip().startswith("#"))
    return len(lines), code


def module_name(package: str, relative: Path) -> tuple[str, bool]:
    parts = [package, *relative.with_suffix("").parts]
    if parts[-1] == "__init__":
        parts.pop()
        return ".".join(parts), True
    return ".".join(parts), False


def resolve_base(entry: Entry, node: ast.ImportFrom) -> list[str] | None:
    if not node.level:
        return [] if node.module is None else node.module.split(".")
    package = entry.name.split(".") if entry.is_package else entry.name.split(".")[:-1]
    if node.level > len(package):
        return None
    base = package[: len(package) - (node.level - 1)]
    if node.module:
        base = base + node.module.split(".")
    return base


def local_names(table: symtable.SymbolTable) -> set[str]:
    """Names a function scope resolves locally, so a load there is not the module import."""
    return {
        symbol.get_name()
        for symbol in table.get_symbols()
        if symbol.is_local() or symbol.is_parameter()
    }


def scan_entry(entry: Entry, source: str, modules: set[str]) -> None:
    """One AST pass: imports with their scope, and loads resolved to the same scope chain.

    A load of name N inside a function counts for an import of N only when no nested
    function, lambda or comprehension between them rebinds N; a function-local import
    therefore keeps its own references while a parameter of the same name does not.
    """
    tree = ast.parse(source, filename=str(entry.path))
    top = symtable.symtable(source, str(entry.path), "exec")
    tables: dict[tuple[str, int], symtable.SymbolTable] = {}

    def collect(table: symtable.SymbolTable) -> None:
        for child in table.get_children():
            if child.get_type() == "function":
                tables[(child.get_name(), child.get_lineno())] = child
            collect(child)

    collect(top)
    names: Counter = Counter()

    def binding_scope(stack: list[tuple[int, frozenset[str]]], name: str) -> int:
        for scope, local in reversed(stack):
            if name in local:
                return scope
        return 0

    def add_import(node: ast.AST, stack: list[tuple[int, frozenset[str]]]) -> None:
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported_root = alias.name.split(".")[0]
                bound_name = alias.asname or imported_root
                scope = binding_scope(stack, bound_name)
                if alias.name not in modules:
                    if imported_root != entry.name.split(".")[0]:
                        entry.externals.append(imported_root)
                    entry.external_bindings.add((bound_name, scope))
                    continue
                entry.bindings.append((alias.name, bound_name, None, scope))
            return
        if not isinstance(node, ast.ImportFrom):
            return
        base = resolve_base(entry, node)
        if base is None:
            return
        for alias in node.names:
            bound_name = alias.asname or alias.name
            scope = binding_scope(stack, bound_name)
            candidate = ".".join([*base, alias.name])
            if candidate in modules:
                entry.bindings.append((candidate, bound_name, None, scope))
                continue
            provider = ".".join(base)
            if provider in modules:
                entry.bindings.append((provider, bound_name, alias.name, scope))
            else:
                if base and base[0] != entry.name.split(".")[0]:
                    entry.externals.append(base[0])
                entry.external_bindings.add((bound_name, scope))

    def visit(node: ast.AST, stack: list[tuple[int, frozenset[str]]]) -> None:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            add_import(node, stack)
            return
        if isinstance(node, ast.Name):
            if isinstance(node.ctx, ast.Load):
                names[(node.id, binding_scope(stack, node.id))] += 1
            return
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            table = tables.get((node.name, node.lineno))
            local = frozenset(local_names(table)) if table is not None else frozenset()
            body = {id(item) for item in node.body}
            for child in ast.iter_child_nodes(node):
                visit(child, stack if id(child) not in body else [*stack, (id(node), local)])
            return
        if isinstance(node, ast.Lambda):
            table = tables.get(("lambda", node.lineno))
            local = frozenset(local_names(table)) if table is not None else frozenset()
            visit(node.args, stack)
            visit(node.body, [*stack, (id(node), local)])
            return
        if isinstance(node, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
            targets = frozenset(
                item.id
                for generator in node.generators
                for item in ast.walk(generator.target)
                if isinstance(item, ast.Name) and isinstance(item.ctx, ast.Store)
            )
            inner = [*stack, (id(node), targets)]
            for index, generator in enumerate(node.generators):
                visit(generator.iter, stack if index == 0 else inner)
                visit(generator.target, inner)
                for condition in generator.ifs:
                    visit(condition, inner)
            if isinstance(node, ast.DictComp):
                visit(node.key, inner)
                visit(node.value, inner)
            else:
                visit(node.elt, inner)
            return
        for child in ast.iter_child_nodes(node):
            visit(child, stack)

    for child in ast.iter_child_nodes(tree):
        visit(child, [])
    entry.names = names


def slice_of(relative: Path, slice_groups: set[str]) -> str:
    parts = relative.parts
    if len(parts) == 1 and relative.name == "__init__.py":
        return "root"
    group = relative.stem if len(parts) == 1 else parts[0]
    if group in slice_groups and len(parts) > 1 and parts[1] != "__init__.py":
        child = relative.stem if len(parts) == 2 else parts[1]
        return f"{group}/{child}"
    return group


# ----------------------------------------------------------------------- analysis


@dataclass
class Analysis:
    package_dir: Path
    entries: dict[str, Entry]
    edges: dict[tuple[str, str], dict]
    slices: dict[str, SliceStats]
    slice_edges: list[dict]
    transitive_dependents: dict[str, int]

    @property
    def loc(self) -> int:
        return sum(e.loc for e in self.entries.values())

    @property
    def code_loc(self) -> int:
        return sum(e.code_loc for e in self.entries.values())


def source_paths(package_dir: Path) -> list[Path]:
    # os.walk can stat symlink targets to decide which names are directories.
    pending = [package_dir]
    paths = []
    while pending:
        parent = pending.pop()
        try:
            with os.scandir(parent) as entries:
                for entry in entries:
                    if entry.is_dir(follow_symlinks=False) and entry.name != "__pycache__":
                        pending.append(parent / entry.name)
                    elif Path(entry.name).suffix == ".py" and entry.is_file(follow_symlinks=False):
                        paths.append(parent / entry.name)
        except OSError as error:
            raise InventoryError("unreadable_directory", parent.name, error) from error
    return sorted(paths)


def build_analysis(package_dir: Path, slice_groups: set[str]) -> Analysis:
    entries: dict[str, Entry] = {}
    sources: dict[str, str] = {}
    for path in source_paths(package_dir):
        relative = path.relative_to(package_dir)
        name, is_package = module_name(package_dir.name, relative)
        if name in entries:
            raise InventoryError("duplicate_module", relative.as_posix())
        try:
            with tokenize.open(path) as source:
                text = source.read()
        except (OSError, SyntaxError, UnicodeError) as error:
            raise InventoryError("unreadable_source", relative.as_posix(), error) from error
        sources[name] = text
        loc, code_loc = count_lines(text)
        entries[name] = Entry(
            name=name,
            path=path,
            rel=relative,
            slice_name=slice_of(relative, slice_groups),
            is_package=is_package,
            loc=loc,
            code_loc=code_loc,
        )
    if not entries:
        raise InventoryError("empty_package", package_dir.name)
    modules = set(entries)
    for entry in entries.values():
        try:
            scan_entry(entry, sources[entry.name], modules)
        except (SyntaxError, ValueError, RecursionError) as error:
            raise InventoryError("invalid_source", entry.rel.as_posix(), error) from error

    edges: dict[tuple[str, str], dict] = {}
    for entry in entries.values():
        providers_by_name: dict[tuple[str, int], set[str]] = defaultdict(set)
        for provider, local, _, scope in entry.bindings:
            providers_by_name[(local, scope)].add(provider)
        for provider, local, symbol, scope in entry.bindings:
            slot = edges.setdefault(
                (entry.name, provider), {"symbols": set(), "names": set(), "refs": 0}
            )
            binding = (local, scope)
            if len(providers_by_name[binding]) == 1 and binding not in entry.external_bindings:
                slot["names"].add(binding)
            if symbol and symbol != "*":
                slot["symbols"].add(symbol)
    for (consumer, _provider), slot in edges.items():
        names = entries[consumer].names
        slot["refs"] = sum(names[(local, scope)] for local, scope in slot["names"])

    slices: dict[str, SliceStats] = {}
    for entry in entries.values():
        stats = slices.setdefault(entry.slice_name, SliceStats(entry.slice_name))
        stats.files += 1
        stats.loc += entry.loc
        stats.code_loc += entry.code_loc

    slice_edges: dict[tuple[str, str], dict] = {}
    for (consumer, provider), slot in edges.items():
        left, right = entries[consumer].slice_name, entries[provider].slice_name
        if left == right:
            slices[left].internal_refs += slot["refs"]
            continue
        target = slice_edges.setdefault(
            (left, right), {"modules": 0, "refs": 0, "symbols": set()}
        )
        target["modules"] += 1
        target["refs"] += slot["refs"]
        target["symbols"] |= slot["symbols"]
    for (left, right), slot in slice_edges.items():
        slices[left].out_refs += slot["refs"]
        slices[left].out_partners.add(right)
        slices[right].in_refs += slot["refs"]
        slices[right].in_partners.add(left)

    reverse: dict[str, set[str]] = defaultdict(set)
    for consumer, provider in edges:
        reverse[provider].add(consumer)
    transitive: dict[str, int] = {}
    for module in entries:
        seen: set[str] = set()
        stack = list(reverse.get(module, ()))
        while stack:
            current = stack.pop()
            if current in seen:
                continue
            seen.add(current)
            stack.extend(reverse.get(current, ()))
        transitive[module] = len(seen - {module})

    ordered = sorted(
        slice_edges.items(), key=lambda item: (-item[1]["refs"], item[0])
    )
    return Analysis(
        package_dir=package_dir,
        entries=entries,
        edges=edges,
        slices=slices,
        slice_edges=[
            {
                "consumer": left,
                "provider": right,
                "modules": slot["modules"],
                "refs": slot["refs"],
                "symbols": sorted(slot["symbols"]),
            }
            for (left, right), slot in ordered
        ],
        transitive_dependents=transitive,
    )


def find_cycles(analysis: Analysis) -> list[list[str]]:
    graph: dict[str, list[str]] = defaultdict(list)
    for consumer, provider in analysis.edges:
        graph[consumer].append(provider)
    index: dict[str, int] = {}
    low: dict[str, int] = {}
    stack: list[str] = []
    on_stack: set[str] = set()
    result: list[list[str]] = []
    counter = 0

    def strongconnect(node: str) -> None:
        nonlocal counter
        index[node] = low[node] = counter
        counter += 1
        stack.append(node)
        on_stack.add(node)
        for neighbour in graph.get(node, ()):
            if neighbour not in index:
                strongconnect(neighbour)
                low[node] = min(low[node], low[neighbour])
            elif neighbour in on_stack:
                low[node] = min(low[node], index[neighbour])
        if low[node] == index[node]:
            component: list[str] = []
            while True:
                member = stack.pop()
                on_stack.discard(member)
                component.append(member)
                if member == node:
                    break
            if len(component) > 1 or node in graph.get(node, ()):
                result.append(sorted(component))

    sys.setrecursionlimit(max(10000, len(graph) * 4))
    for node in graph:
        if node not in index:
            strongconnect(node)
    return sorted(result, key=len, reverse=True)


def git_provenance(repo_root: Path, git_env: dict | None = None) -> tuple[str, int] | None:
    if git_env == {}:
        return None
    command = ["git", "-c", "core.fsmonitor=false", "-C", str(repo_root)]
    environment = dict(os.environ if git_env is None else git_env, GIT_OPTIONAL_LOCKS="0")
    try:
        head = subprocess.run(
            [*command, "rev-parse", "--short", "HEAD"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
            env=environment,
        )
        if head.returncode != 0:
            return None
        dirty = subprocess.run(
            [*command, "status", "--porcelain", *(["--ignore-submodules=all"] if git_env else [])],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
            env=environment,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if dirty.returncode != 0:
        return None
    return head.stdout.strip(), len([line for line in dirty.stdout.splitlines() if line.strip()])


# ----------------------------------------------------------------------- renderers


def human(value: int) -> str:
    return f"{value:,}"


def bar(value: int, maximum: int, width: int = 14) -> str:
    if maximum <= 0 or value <= 0:
        return ""
    filled = max(1, round(value / maximum * width))
    return "\u2588" * filled


def table(headers: list[str], rows: list[list[str]], aligns: str | None = None) -> list[str]:
    if not rows:
        return ["  (none)"]
    widths = [len(headers[i]) for i in range(len(headers))]
    for row in rows:
        for i, cell in enumerate(row):
            widths[i] = max(widths[i], len(cell))
    aligns = aligns or "l" * len(headers)
    out = []
    out.append("  " + "  ".join(headers[i].ljust(widths[i]) for i in range(len(headers))))
    out.append("  " + "  ".join("-" * widths[i] for i in range(len(headers))))
    for row in rows:
        cells = []
        for i, cell in enumerate(row):
            cells.append(cell.rjust(widths[i]) if aligns[i] == "r" else cell.ljust(widths[i]))
        out.append("  " + "  ".join(cells).rstrip())
    return out


def md_table(headers: list[str], rows: list[list[str]], aligns: str | None = None) -> list[str]:
    aligns = aligns or "l" * len(headers)
    marker = {"l": ":---", "r": "---:", "c": ":---:"}
    lines = ["| " + " | ".join(headers) + " |"]
    lines.append("| " + " | ".join(marker[a] for a in aligns) + " |")
    for row in rows:
        lines.append("| " + " | ".join(row) + " |")
    return lines


# ---------------------------------------------------------------------------- tree


@dataclass
class Node:
    name: str
    is_dir: bool
    loc: int = 0
    files: int = 0
    children: dict[str, Node] = field(default_factory=dict)


def build_tree(analysis: Analysis) -> Node:
    root = Node("/", True)
    for entry in analysis.entries.values():
        node = root
        parts = list(entry.rel.parts)
        for part in parts[:-1]:
            node = node.children.setdefault(part, Node(part, True))
        node.children[parts[-1]] = Node(parts[-1], False, loc=entry.loc, files=1)

    def total(node: Node) -> None:
        if not node.is_dir:
            return
        node.loc = 0
        node.files = 0
        for child in node.children.values():
            total(child)
            node.loc += child.loc
            node.files += child.files

    total(root)
    return root


def tree_labels(root: Node) -> list[tuple[str, int]]:
    labels: list[tuple[str, int]] = []

    def walk(node: Node, prefix: str) -> None:
        items = sorted(node.children.values(), key=lambda item: (-item.loc, item.name))
        for index, child in enumerate(items):
            last = index == len(items) - 1
            connector = "\u2514\u2500\u2500 " if last else "\u251c\u2500\u2500 "
            suffix = "/" if child.is_dir else ""
            labels.append((f"{prefix}{connector}{child.name}{suffix}", child.loc))
            if child.is_dir:
                walk(child, prefix + ("    " if last else "\u2502   "))

    walk(root, "")
    return labels


def format_tree(labels: list[tuple[str, int]]) -> list[str]:
    if not labels:
        return []
    width = max(len(label) for label, _ in labels)
    return [f"{label}{' ' * (width - len(label) + 2)}{human(loc):>7}" for label, loc in labels]


def abbrev_map(names: list[str]) -> dict[str, str]:
    result: dict[str, str] = {}
    used: set[str] = set()
    for name in names:
        tail = name.split("/")[-1]
        candidate = tail[:5]
        while candidate in used and len(candidate) < len(tail):
            candidate = tail[: len(candidate) + 1]
        while candidate in used:
            candidate += "."
        used.add(candidate)
        result[name] = candidate
    return result


def render_matrix(analysis: Analysis, columns: int = 10) -> list[str]:
    providers = [
        name
        for name in sorted(analysis.slices, key=lambda item: -analysis.slices[item].in_refs)
        if analysis.slices[name].in_refs
    ][:columns]
    consumers = [
        name
        for name in sorted(analysis.slices, key=lambda item: -analysis.slices[item].out_refs)
        if analysis.slices[name].out_refs
    ]
    cell: dict[tuple[str, str], int] = {}
    other: Counter = Counter()
    for edge in analysis.slice_edges:
        if edge["provider"] in providers:
            cell[(edge["consumer"], edge["provider"])] = edge["refs"]
        else:
            other[edge["consumer"]] += edge["refs"]

    codes = abbrev_map(providers)
    width = 7
    header = "consumer \\ provider".ljust(24) + "".join(codes[p].rjust(width) for p in providers)
    header += "  other"
    lines = [header, "-" * len(header)]
    for consumer in consumers:
        row = consumer.ljust(24)
        for provider in providers:
            value = cell.get((consumer, provider), 0)
            row += (str(value) if value else "·").rjust(width)
        row += f"{other[consumer]:>7}"
        lines.append(row)
    lines.append("")
    lines.append("  legend: " + "  ".join(f"{codes[p]}={p}" for p in providers))
    return lines


def render_terminal(analysis: Analysis, args: argparse.Namespace) -> str:
    entries = analysis.entries
    slices = analysis.slices
    root_node = build_tree(analysis)
    labels = tree_labels(root_node)
    max_slice = max((s.loc for s in slices.values()), default=1)
    max_edge = max((e["refs"] for e in analysis.slice_edges), default=1)

    out: list[str] = []
    out.append(f"{analysis.package_dir.name} \u2014 Python source inventory")
    out.append("=" * 78)
    out.append(f"root   {analysis.package_dir}")
    out.append(
        f"files  {len(entries)} \u00b7 lines {human(analysis.loc)} \u00b7 "
        f"code lines {human(analysis.code_loc)} (no blanks/comments)"
    )
    provenance = git_provenance(analysis.package_dir, getattr(args, "git_env", None))
    if provenance:
        out.append(f"git    {provenance[0]} \u00b7 {provenance[1]} changed paths in working tree")
    out.append("")

    out.append(f"1. SOURCE TREE \u2014 {len(entries)} files, {human(analysis.loc)} lines")
    out.append(f"{analysis.package_dir.name}/  {len(entries)} files \u00b7 {human(analysis.loc)} lines")
    out.extend(format_tree(labels))
    out.append("")

    out.append("2. SLICES \u2014 size, coupling and balance")
    rows = []
    for stats in sorted(slices.values(), key=lambda item: -item.loc):
        share = 100 * stats.loc / analysis.loc if analysis.loc else 0
        rows.append(
            [
                stats.name,
                str(stats.files),
                human(stats.loc),
                f"{share:4.1f}%",
                f"{stats.out_refs} / {len(stats.out_partners)}",
                f"{stats.in_refs} / {len(stats.in_partners)}",
                f"{stats.cohesion * 100:3.0f}%",
                f"{stats.instability:.2f}",
                bar(stats.loc, max_slice, 10),
            ]
        )
    headers = ["slice", "files", "lines", "%src", "out refs/partners", "in refs/partners", "cohesion", "I", ""]
    out.extend(table(headers, rows, "lrrrrrrrl"))
    out.append("  I = instability = providers / (providers + consumers) at slice level; 1.0 = top of the stack.")
    out.append("")

    top = analysis.slice_edges[: args.top]
    out.append(f"3. SLICE DEPENDENCIES \u2014 top {len(top)} of {len(analysis.slice_edges)} directed pairs by refs")
    rows = []
    for edge in top:
        total = slices[edge["consumer"]].out_refs
        share = 100 * edge["refs"] / total if total else 0
        rows.append(
            [
                edge["consumer"],
                edge["provider"],
                str(edge["modules"]),
                str(len(edge["symbols"])),
                str(edge["refs"]),
                f"{share:4.0f}%",
                bar(edge["refs"], max_edge, 12),
            ]
        )
    out.extend(table(["consumer", "\u2192 provider", "mod", "sym", "refs", "share", ""], rows, "llrrrrr"))
    out.append("")

    if args.matrix:
        out.append("3b. SLICE MATRIX — refs per consumer (row) to provider (column)")
        out.extend(render_matrix(analysis))
        out.append("")

    file_edges = sorted(analysis.edges.items(), key=lambda item: -item[1]["refs"])[: args.top]
    out.append(f"4. TOP FILE-LEVEL IMPORTS \u2014 {len(file_edges)} heaviest import pairs")
    for (consumer, provider), slot in file_edges:
        symbols = ", ".join(sorted(slot["symbols"])[:6])
        if len(slot["symbols"]) > 6:
            symbols += f", +{len(slot['symbols']) - 6}"
        out.append(f"  {consumer} \u2192 {provider}")
        out.append(f"    {slot['refs']} refs \u00b7 {len(slot['symbols'])} symbols" + (f" ({symbols})" if symbols else ""))
    out.append("")

    hubs = sorted(entries.values(), key=lambda entry: (-analysis.transitive_dependents[entry.name], entry.name))
    hubs = [entry for entry in hubs if analysis.transitive_dependents[entry.name] > 0][: args.top]
    out.append("5. HUBS \u2014 modules with the widest transitive blast radius")
    rows = []
    for entry in hubs:
        fan_in = sum(1 for consumer, provider in analysis.edges if provider == entry.name)
        rows.append(
            [
                entry.name,
                entry.slice_name,
                human(entry.loc),
                str(fan_in),
                str(analysis.transitive_dependents[entry.name]),
            ]
        )
    out.extend(table(["module", "slice", "lines", "direct users", "transitive users"], rows, "llrrr"))
    out.append("")

    cycles = find_cycles(analysis)
    out.append(f"6. STATIC IMPORT CYCLES \u2014 {len(cycles)} cyclic component(s)")
    if cycles:
        for component in cycles[:5]:
            out.append(f"  {len(component)} modules: {', '.join(component[:6])}" + (" ..." if len(component) > 6 else ""))
    else:
        out.append("  none in the explicit import graph.")
    out.append("")

    external = Counter()
    for entry in entries.values():
        external.update(entry.externals)
    out.append(f"7. EXTERNAL ROOTS \u2014 {len(external)} distinct package names in imports")
    rows = [[name, str(count)] for name, count in external.most_common(12)]
    out.extend(table(["package", "import sites"], rows, "lr"))
    out.append("")
    out.append(METHOD)
    return "\n".join(out)


def render_markdown(analysis: Analysis, args: argparse.Namespace) -> str:
    slices = analysis.slices
    root_node = build_tree(analysis)
    lines: list[str] = []
    lines.append("# Python source inventory")
    lines.append("")
    lines.append(
        f"Generated {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')} from {analysis.package_dir}: "
        f"{len(analysis.entries)} files, {human(analysis.loc)} lines "
        f"({human(analysis.code_loc)} code lines)."
    )
    provenance = git_provenance(analysis.package_dir, getattr(args, "git_env", None))
    if provenance:
        lines.append(f"Git {provenance[0]}, {provenance[1]} changed paths in the working tree.")
    lines.append("")
    lines.append(METHOD)
    lines.append("Sym counts distinct imported names. Mod counts distinct module pairs.")
    lines.append("")

    lines.append("## Tree")
    lines.append("")
    lines.append(FENCE + "text")
    lines.append(f"{analysis.package_dir.name}/  {len(analysis.entries)} files \u00b7 {human(analysis.loc)} lines")
    lines.extend(format_tree(tree_labels(root_node)))
    lines.append(FENCE)
    lines.append("")

    lines.append("## Slices")
    lines.append("")
    rows = []
    for stats in sorted(slices.values(), key=lambda item: -item.loc):
        share = 100 * stats.loc / analysis.loc if analysis.loc else 0
        rows.append(
            [
                f"{stats.name}",
                str(stats.files),
                human(stats.loc),
                f"{share:.1f}%",
                str(stats.out_refs),
                str(stats.in_refs),
                f"{stats.cohesion * 100:.0f}%",
                f"{stats.instability:.2f}",
            ]
        )
    lines.extend(
        md_table(
            ["slice", "files", "lines", "% src", "out refs", "in refs", "cohesion", "I"],
            rows,
            "lrrrrrrr",
        )
    )
    lines.append("")

    lines.append(f"## Slice dependencies (top {args.top})")
    lines.append("")
    rows = []
    for edge in analysis.slice_edges[: args.top]:
        total = slices[edge["consumer"]].out_refs
        share = 100 * edge["refs"] / total if total else 0
        rows.append(
            [
                edge["consumer"],
                edge["provider"],
                str(edge["modules"]),
                str(len(edge["symbols"])),
                str(edge["refs"]),
                f"{share:.0f}%",
            ]
        )
    lines.extend(md_table(["consumer", "provider", "mod", "sym", "refs", "share"], rows, "llrrrr"))
    lines.append("")

    if args.matrix:
        lines.append("## Slice matrix")
        lines.append("")
        lines.append(FENCE + "text")
        lines.extend(render_matrix(analysis))
        lines.append(FENCE)
        lines.append("")

    lines.append("## Hubs")
    lines.append("")
    rows = []
    hubs = sorted(analysis.entries.values(), key=lambda entry: -analysis.transitive_dependents[entry.name])
    for entry in [e for e in hubs if analysis.transitive_dependents[e.name] > 0][: args.top]:
        fan_in = sum(1 for _, provider in analysis.edges if provider == entry.name)
        rows.append(
            [
                entry.name,
                entry.slice_name,
                human(entry.loc),
                str(fan_in),
                str(analysis.transitive_dependents[entry.name]),
            ]
        )
    lines.extend(md_table(["module", "slice", "lines", "direct users", "transitive users"], rows, "llrrr"))
    lines.append("")

    cycles = find_cycles(analysis)
    lines.append(f"## Cycles: {len(cycles)}")
    lines.append("")
    lines.extend("- " + ", ".join(component) for component in cycles)
    if not cycles:
        lines.append("None in the explicit import graph.")
    lines.append("")
    return "\n".join(lines)


def export_json(analysis: Analysis) -> dict:
    return {
        "schema": "python-code-map/1",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "root": str(analysis.package_dir),
        "method": METHOD,
        "summary": {
            "files": len(analysis.entries),
            "lines": analysis.loc,
            "code_lines": analysis.code_loc,
            "modules": len(analysis.entries),
            "edges": len(analysis.edges),
        },
        "slices": {
            name: {
                "files": stats.files,
                "lines": stats.loc,
                "code_lines": stats.code_loc,
                "out_refs": stats.out_refs,
                "in_refs": stats.in_refs,
                "internal_refs": stats.internal_refs,
                "out_partners": sorted(stats.out_partners),
                "in_partners": sorted(stats.in_partners),
                "instability": round(stats.instability, 4),
                "cohesion": round(stats.cohesion, 4),
            }
            for name, stats in sorted(analysis.slices.items())
        },
        "slice_edges": analysis.slice_edges,
        "modules": {
            entry.name: {
                "slice": entry.slice_name,
                "path": entry.rel.as_posix(),
                "lines": entry.loc,
                "code_lines": entry.code_loc,
                "transitive_dependents": analysis.transitive_dependents[entry.name],
            }
            for entry in sorted(analysis.entries.values(), key=lambda item: item.name)
        },
        "edges": [
            {
                "consumer": consumer,
                "provider": provider,
                "refs": slot["refs"],
                "symbols": sorted(slot["symbols"]),
            }
            for (consumer, provider), slot in sorted(
                analysis.edges.items(), key=lambda item: (-item[1]["refs"], item[0])
            )
        ],
    }


def export_mermaid(analysis: Analysis, min_refs: int) -> str:
    names = sorted(analysis.slices)
    ids = {name: f"s{index}" for index, name in enumerate(names)}
    lines = ["%% Static imports. Edge weights are estimated lexical references.", "flowchart LR"]
    for name in names:
        stats = analysis.slices[name]
        label = name.replace("&", "&amp;").replace('"', "&quot;").replace("\n", " ")
        lines.append(f'  {ids[name]}["{label}<br/>{human(stats.loc)} loc"]')
    for edge in analysis.slice_edges:
        if edge["refs"] >= min_refs:
            lines.append(f"  {ids[edge['consumer']]} -->|{edge['refs']}| {ids[edge['provider']]}")
    return "\n".join(lines)


def render_focus(analysis: Analysis, focus: str) -> str:
    name = focus.rstrip("/")
    stats = analysis.slices[name]
    out = [f"{name}: {stats.files} files, {human(stats.loc)} lines, {human(stats.code_loc)} code lines"]
    out.append(f"out {stats.out_refs} refs to {len(stats.out_partners)} slices; in {stats.in_refs} refs from {len(stats.in_partners)}")
    out.append("")
    out.append("depends on:")
    for edge in [e for e in analysis.slice_edges if e["consumer"] == name]:
        out.append(
            f"  \u2192 {edge['provider']:<26} {edge['refs']:>5} refs \u00b7 {edge['modules']} mod \u00b7 "
            + ", ".join(edge["symbols"][:5])
        )
    out.append("used by:")
    for edge in [e for e in analysis.slice_edges if e["provider"] == name]:
        out.append(
            f"  \u2190 {edge['consumer']:<26} {edge['refs']:>5} refs \u00b7 {edge['modules']} mod \u00b7 "
            + ", ".join(edge["symbols"][:5])
        )
    out.append("")
    out.append("files:")
    for entry in sorted((e for e in analysis.entries.values() if e.slice_name == name), key=lambda e: -e.loc):
        out.append(f"  {entry.rel.as_posix():<46} {entry.loc:>6} lines")
    out.extend(("", METHOD))
    return "\n".join(out)


# ----------------------------------------------------------------------------- cli


class Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        self.print_usage(sys.stderr)
        raise InventoryError("invalid_arguments", "CLI")


def cli() -> Parser:
    parser = Parser(description=__doc__.splitlines()[0])
    parser.add_argument("package_dir", metavar="PACKAGE_DIR", type=Path, help="directory of the Python package to scan")
    parser.add_argument(
        "--slice-group", metavar="NAME", action="append", default=[],
        help="split this top-level directory one level deeper (repeatable)",
    )
    parser.add_argument("--top", type=int, default=20, help="rows per ranked section (default: 20)")
    parser.add_argument("--matrix", action="store_true", help="append a slice-by-slice heat matrix")
    parser.add_argument("--focus", help="print one slice's providers, consumers and files")
    parser.add_argument("--md", type=Path, help="write a Markdown report to this path")
    parser.add_argument("--json", type=Path, help="write the dependency graph as JSON")
    parser.add_argument("--mermaid", type=Path, help="write a Mermaid flowchart of slice dependencies")
    parser.add_argument("--mermaid-min-refs", type=int, default=0, help="edge threshold for Mermaid (default: 0)")
    return parser


def output_paths(args: argparse.Namespace, package_dir: Path) -> dict[str, Path]:
    outputs: dict[str, Path] = {}
    for format_name in ("md", "json", "mermaid"):
        requested = getattr(args, format_name)
        if requested is None:
            continue
        path = requested.resolve()
        if (
            path.is_relative_to(package_dir)
            or path.name.casefold() == "map.md"
            or path.suffix.casefold() == ".py"
        ):
            raise InventoryError("protected_output", requested.name)
        if requested.is_symlink() or (path.exists() and not path.is_file()):
            raise InventoryError("invalid_output", requested.name)
        if path in outputs.values():
            raise InventoryError("duplicate_output", requested.name)
        outputs[format_name] = path
    return outputs


def write_report(path: Path, report: str) -> None:
    temporary = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", prefix=".code-map-", dir=path.parent, delete=False,
        ) as file:
            temporary = Path(file.name)
            file.write(report + "\n")
        temporary.replace(path)
        temporary = None
    except OSError as error:
        raise InventoryError("write_failed", path.name, error) from error
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def main(argv: list[str] | None = None, *, options: argparse.Namespace | None = None,
         run: str = "", emit=event) -> int:
    """The CLI parses argv. Embedded callers supply already typed options and their own trace."""
    run = run or uuid.uuid4().hex[:8]
    step = "arguments"
    result = 1
    emit(run, 8, "STARTED")
    try:
        args = options if options is not None else cli().parse_args(argv)
        if args.top < 0 or args.mermaid_min_refs < 0:
            raise InventoryError("negative_limit", "CLI")
        if any(not group.isidentifier() or keyword.iskeyword(group) for group in args.slice_group):
            raise InventoryError("invalid_slice_group", "CLI")
        if args.package_dir.is_symlink() or not args.package_dir.is_dir():
            raise InventoryError("expected_package_directory", args.package_dir.name)
        package_dir = args.package_dir.resolve()
        if not package_dir.name.isidentifier() or keyword.iskeyword(package_dir.name):
            raise InventoryError("invalid_package_name", package_dir.name)
        outputs = output_paths(args, package_dir)

        step = "scan"
        analysis = build_analysis(package_dir, set(args.slice_group))
        emit(run, 9, "SCANNED", files=len(analysis.entries), modules=len(analysis.entries), edges=len(analysis.edges))

        step = "render"
        if args.focus is not None:
            focus = args.focus.rstrip("/")
            if focus not in analysis.slices:
                raise InventoryError("unknown_slice", focus)
            report = render_focus(analysis, focus)
            if args.matrix:
                report += "\n\n" + "\n".join(render_matrix(analysis))
        else:
            report = render_terminal(analysis, args)
        exporters = {
            "md": lambda: render_markdown(analysis, args),
            "json": lambda: json.dumps(export_json(analysis), ensure_ascii=True, indent=2),
            "mermaid": lambda: export_mermaid(analysis, args.mermaid_min_refs),
        }
        reports = {name: exporters[name]() for name in outputs}
        step = "export"
        for name, path in outputs.items():
            write_report(path, reports[name])
            emit(run, 8, "EXPORTED", format=name, file=path.name)
        step = "stdout"
        print(report)
        result = 0
    except InventoryError as error:
        original = error.original or error
        facts = {}
        if isinstance(original, SyntaxError) and original.lineno is not None:
            facts["line"] = original.lineno
        emit(run, 10, "FAILED", step=step, cause=error.reason, item=error.item, error=type(original).__name__, **facts)
        result = 2
    except Exception as error:
        emit(run, 10, "FAILED", step=step, cause="unexpected_error", error=type(error).__name__)
    except SystemExit as exit_signal:
        # argparse exits normally after printing its help text.
        result = exit_signal.code
    finally:
        emit(run, 8, "FINISHED", outcome="ok" if result == 0 else "failed", exit=result)
    return result


if __name__ == "__main__":
    raise SystemExit(main())
