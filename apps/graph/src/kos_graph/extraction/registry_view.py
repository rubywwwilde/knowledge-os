"""The registry as the extraction sees it: the closed list of types and classes the model may name (SPEC-069, step 8).

Built from SPEC-070's loaded `Registry` (object types, classes, members), never from a file of its own. The one-line
definitions below are this module's: the registry format has no field for them.
"""

from __future__ import annotations

RESERVED_OBJECT_TYPES = ("content", "meeting_recording", "assertion")
RESERVED_LINK_TYPES = ("records",)
MODEL_VALUE_CLASSES = ("state", "due_date", "role")

DEFINITIONS = {
    "person": "A human being who is named in the text, for example a participant, a colleague, a student or a founder.",
    "organization": "A company, fund, team or other organised body of people with a name.",
    "product": "A product, tool, app or service that is made, sold or used; not an idea, teaching, principle or term that a text names or explains, nor a written work such as a book, article or essay.",
    "work": "Anything that is done or carried out; the parent of Project, Task, Meeting and System work. Use a subtype where one fits.",
    "project": "An organised undertaking with a goal and a span of time, such as a course, a deal, a round of investment or a build.",
    "task": "One action that a definite doer from the world of the notes promised, offered, was asked or agreed to do, perhaps with a due date: the doer, or the one asked, is a person, team or organisation the note names or identifies, or the owner of the notes, and a to-do that the owner of the notes sets counts as promised. It is a task whether still open or already done, when the note says it was promised, offered, asked or agreed; an action only reported as done is not a task. A call, a piece of advice or an exhortation that a text addresses to all its readers or to anyone in general is not a task, nor is a rule or a practice it recommends, nor an instruction between figures of a story, a scripture or an example that the text retells or quotes: they are not from the world of the notes. It is an object of its own beside any thing it concerns.",
    "meeting": "A dated gathering of people, past or planned, also one the note names only in passing: a meeting, a call, a lesson or class session, a dinner.",
    "system_work": "Work done by or on a computer system: a job, a run, a migration or a deployment.",
    "content": "The bytes of a source, such as a file; made by code.",
    "meeting_recording": "A type of Content that records a meeting; made by code.",
    "assertion": "One claim with its time and source; made by code.",
    "participant_of": "A person takes part in a piece of work, such as a meeting or a project.",
    "part_of": "A piece of work belongs to a project.",
    "assigned_to": "A task is assigned to a person who is to do it.",
    "member_of": "A person belongs to an organization.",
    "about": "A piece of work concerns a product.",
    "records": "A content records a meeting; made by code.",
    "mentioned_in": "An object is named in a meeting or a content; made by code from the objects found.",
    "same_as": "Two names stand for one individual; not written in week 50.",
    "possibly_same_as": "Two objects may be one individual; made by code when matching is unsure.",
    "state": "How far a task or project has got: one of the members listed.",
    "due_date": "The date a task is due, exactly as the text writes it.",
    "role": "The part a person plays, as the text words it.",
}


def definition_of(registry, key: str) -> str:
    """A type's or class's definition: a release entry's (the last `widen` that gave one for a class), else the module's text."""
    return registry.definitions.get(key) or DEFINITIONS.get(key, "")


def _fold(text: str) -> str:
    return " ".join(str(text).casefold().split())


def _member_name(member) -> str:
    return member.name


class ModelView:
    def __init__(self, registry):
        self.registry = registry
        self.version = registry.version

    def definition(self, key: str) -> str:
        return definition_of(self.registry, key)

    # ---- what the model may name
    def object_types(self) -> list:
        types = [t for t in self.registry.ordered_types() if not t.system]
        if "assertion" in self.registry.object_types:
            types.append(self.registry.object_types["assertion"])   # shown as made by code
        return types

    def link_types(self) -> list:
        return [c for c in self.registry.classes.values() if c.kind == "link"]

    def value_classes(self) -> list:
        return [self.registry.classes[k] for k in MODEL_VALUE_CLASSES if k in self.registry.classes]

    def members_of(self, class_key: str) -> list:
        cls = self.registry.classes.get(class_key)
        if cls is None or cls.value_kind != "objects":
            return []
        wanted = set(cls.object_types)
        return [m for m in self.registry.members.values() if m.type in wanted]

    @staticmethod
    def _match(entries, text):
        folded = _fold(text)
        for entry in entries:
            if folded in {_fold(entry.key), _fold(entry.name), *(_fold(a) for a in entry.aliases)}:
                return entry.key
        return None

    def resolve_object_type(self, text: str) -> str | None:
        return self._match(self.object_types(), text)

    def resolve_link_type(self, text: str) -> str | None:
        return self._match(self.link_types(), text)

    def resolve_value_class(self, text: str) -> str | None:
        return self._match(self.value_classes(), text)

    def resolve_member(self, class_key: str, text: str) -> str | None:
        folded = _fold(text).replace("_", " ")
        for member in self.members_of(class_key):
            suffix = member.key.split(".", 1)[-1].replace("_", " ")
            if folded in {_fold(member.name).replace("_", " "), suffix, _fold(member.key).replace("_", " ")}:
                return member.key
        return None

    def resolve_type_or_link(self, text: str) -> str | None:
        return self.resolve_object_type(text) or self.resolve_link_type(text)

    @staticmethod
    def is_reserved(kind: str, key: str) -> bool:
        return key in (RESERVED_OBJECT_TYPES if kind == "object" else RESERVED_LINK_TYPES)

    def mentioned_in_subjects(self) -> list:
        cls = self.registry.classes.get("mentioned_in")
        return list(cls.subject_types) if cls else []

    def mentioned_in_applies(self, type_key: str) -> bool:
        return any(self.registry.is_a(type_key, s) for s in self.mentioned_in_subjects())

    # ---- the block
    def render(self) -> str:
        lines = [f"Registry {self.version}. Use only these types. Types marked \"made by code\" are not extracted by you.", "",
                 "Object types:"]
        for t in self.object_types():
            mark = " (made by code)" if t.key in RESERVED_OBJECT_TYPES else ""
            parent = f" [under {self.registry.object_types[t.parent].name}]" if t.parent in self.registry.object_types else ""
            lines.append(f"- {t.name}{parent}{mark}: {self.definition(t.key)}".rstrip(": ").rstrip())
        lines += ["", "Link types:"]
        for c in self.link_types():
            mark = " (made by code)" if c.key in RESERVED_LINK_TYPES else ""
            sub = ", ".join(self.registry.object_types[s].name for s in c.subject_types if s in self.registry.object_types)
            obj = ", ".join(self.registry.object_types[s].name for s in c.object_types if s in self.registry.object_types)
            lines.append(f"- {c.name}{mark} ({sub or 'any'} -> {obj or 'any'}): {self.definition(c.key)}".rstrip(": ").rstrip())
        lines += ["", "Value classes (give them as `value` items):"]
        for c in self.value_classes():
            members = self.members_of(c.key)
            tail = f" Members: {', '.join(m.name for m in members)}." if members else ""
            subjects = ", ".join(self.registry.object_types[s].name for s in c.subject_types if s in self.registry.object_types)
            lines.append(f"- {c.name} (of {subjects}): {self.definition(c.key)}{tail}")
        return "\n".join(lines)
