"""The data blocks of the staged passes (SPEC-074 "One staged run"): what each pass is shown of the registry, the objects found
and the inbox, rendered one line each."""

from __future__ import annotations

from kos_graph.registry import CODE_LINKS

VALUE_HEADER = "Value classes (give them as `value` items):"


# The staged passes' own line for Work: Project, Task and Meeting are shown beside it as pass roots (SPEC-074 8R). The module's
# definition of `work` (`registry_view.DEFINITIONS`) belongs to the single run's request and is not changed.
STAGED_DEFINITIONS = {"work": "Anything done or carried out that is not a project, a task or a meeting."}


def _definition(view, key: str) -> str:
    return STAGED_DEFINITIONS.get(key) or view.definition(key)


def _line(view, t) -> str:
    return f"- {t.name}: {_definition(view, t.key)}".rstrip(": ").rstrip()


def roots_registry(view) -> str:
    """`- <Name>: <definition>` for each pass root, in registry order."""
    return "\n".join(_line(view, t) for t in view.registry.pass_roots())


def subtree_text(view, root: str) -> str:
    """The root, then each of its extractable subtypes (pass roots among them), as `- <Name>: <definition>`; no line names a type
    made by code."""
    reg = view.registry
    return "\n".join(_line(view, reg.object_types[k]) for k in reg.staged_subtree(root))


def type_label(view, type_key: str) -> str:
    """A known object's type as the roots pass shows it: the name of the object's own type, exactly as the roots block (or, for a
    hidden subtype, the subtypes pass) names it, never with its parent."""
    t = view.registry.object_types.get(type_key)
    return t.name if t is not None else type_key


def candidate_line(view):
    """The candidate line of SPEC-069 with the type written for the roots pass."""
    def line(label, known) -> str:
        aliases = f" | aliases: {'; '.join(known.aliases)}" if known.aliases else ""
        return f"{label} | {type_label(view, known.type_key)} | {known.name}{aliases}"
    return line


def subtype_objects(rows: list) -> str:
    """`<id> | <name> | "<quote>"` for each object left to the subtypes pass."""
    return "\n".join(f'{ident} | {name} | "{quote}"' for ident, name, quote in rows)


def link_types_text(view, listed_types: set) -> str:
    """Link classes not made by code whose domain and range each hold a type of a listed object, then the value classes whose
    domain holds one."""
    reg = view.registry

    def holds(types: list) -> bool:
        return not types or any(reg.compatible(s, t) for s in types for t in listed_types)

    lines = []
    for c in view.link_types():
        if c.key in CODE_LINKS:
            continue
        if not any(reg.compatible(s, t) for s in c.subject_types for t in listed_types) or not holds(c.object_types):
            continue
        sub = ", ".join(reg.object_types[s].name for s in c.subject_types if s in reg.object_types)
        obj = ", ".join(reg.object_types[s].name for s in c.object_types if s in reg.object_types)
        lines.append(f"- {c.name} ({sub or 'any'} -> {obj or 'any'}): {view.definition(c.key)}".rstrip(": ").rstrip())
    values = []
    for c in view.value_classes():
        if not any(reg.compatible(s, t) for s in c.subject_types for t in listed_types):
            continue
        members = view.members_of(c.key)
        tail = f" Members: {', '.join(m.name for m in members)}." if members else ""
        subjects = ", ".join(reg.object_types[s].name for s in c.subject_types if s in reg.object_types)
        values.append(f"- {c.name} (of {subjects}): {view.definition(c.key)}{tail}")
    if values:
        lines += ["", VALUE_HEADER, *values] if lines else [VALUE_HEADER, *values]
    return "\n".join(lines)
