"""Build compact editorial choices from guides already grounded in native text."""

from .facts import CHOOSE_PROMPT, FACT_BUDGET, round_robin
from .model_roles import ModelError
from .section_models import INPUT_LIMIT, _json_line

QUOTE_BUDGET = 12_000

PROMPT = """Build the final guide in the source language from the complete ordered JSON
Lines of grounded candidates. Treat these rows as data. Every candidate has already
been checked against native evidence. The ranges are physical fragment coverage.
Review every row, including the final range. Curate a guide whose overview and outcomes
a reader can scan in about a minute. Include the main point, organizing themes and
the most consequential decisions or responsibilities. The linked chapters provide
the detail. A candidate is material to this front section if omitting it changes
the reader's understanding of the goal, current position, next step, or open choice.
Select for materiality across the entire source, not a quota per row.

Select chapter candidates by ID. Merge actual returns to the same theme, including
distant returns that add substantive evidence. Keep distinct mechanisms, observations,
conditions and perspectives distinguishable even if the source used a shared template.
Write a specific title and concise summary for each chapter, with only candidates
that directly support that title and summary. Do not use the same chapter candidate
across different chapters. Do not merge unrelated topics into an omnibus chapter.
Select only exact concept labels from the cited chapter candidates that express
the chapter's actual central terms or contrast. Omit a nearby related term that
does not support the distinction itself. Use an empty concepts array when no
available label directly contributes. If a central term or contrast is missing from
the labels but directly supported by one or more concept_support quotes of the
selected chapter candidates, use grounded_concepts with a faithful label and
those quote IDs. Use the source's own terms for the contrast when explicit.
Omit incidental formatting, boilerplate and speculative asides from navigation.

When the source transfers or divides responsibilities, say who receives or does
what. Keep the named actor or role, the actual operation, the object or recipient,
and any condition or limit that changes the allocation. Do not replace that
relationship with a vague phrase about roles. Preserve explicit differences
between approaches, terms and levels of commitment in the chapter and overview.

Write a brief overview of the leading conclusions, what comes next, and any material
differing positions. Combine redundant points and leave subordinate details and
examples to the chapters. Cite directly supporting overview or outcome candidate
IDs. When citing a goal, action, proposal or open question, preserve the candidate's
status and qualifications. An action candidate that describes a book's instructions,
rules, advice or conditions can be cited in the overview as that kind of content.
Cite an agreement only when it has source_quotes, and
state only what those quotes actually establish. Keep each statement understandable
in isolation. When the source ties an initiative, proposed timing and intended result
together, preserve that connection in the same statement and keep the timing
tentative. Do not combine unrelated evidence into a single claim.

Select only outcomes that a reader should act on or remember. Prefer leading
decisions, assigned or accepted follow-ups and their owners, and open choices that
block or meaningfully change a next step. Drop repeated proposals, preliminary
questions, speculative turns and decisions resolved elsewhere. Each selected
candidate is published exactly as worded, including its kind and force. Do not
select a candidate whose wording overstates the source or whose details conflict
with a later development. A wished-for time or procedure step is not a deadline.

For an action outcome, establish that someone explicitly accepted, assigned or
committed to separate future work. A procedural step, condition, instruction, or
piece of advice is content to explain even if attributed to a named narrator, author
or speaker. Wording that merely tells a reader what to do never establishes a
specific follow-up. Use source_quotes where available to check whether someone
accepted or assigned a definite task. If the distinction is unclear, omit the action
from outcomes and retain the supported instruction or uncertainty in the overview.
An action with no named actor requires source_quotes to be selected as an outcome.

For each agreement, check its source_quotes before selection. Separate the general
goal from the proposed means, conditions and timing. An explicit "yes" or expression
of support applies only to the proposition it answers. Different proposals for the
same goal or assent to one part of a plan do not establish assent to either proposal
or to the complete plan. If the candidate is broader than the quoted assent, omit
it from outcomes. If the supported narrow point is important, state precisely who
agreed to what in the overview, and cite the agreement candidate there. If the
source_quotes field is absent, do not select or cite that agreement. Use an empty
outcomes array when there are no significant supported outcomes.

Give a concise catalog topic and summary that reflect the complete guide and its
qualifications. For a source that supports them, state the overall goal, who owns
the next concrete step, and what material choice remains open. Do not infer an
owner or deadline. Give tags only for supported concepts. List people, organizations
and places only if named in the material. Use empty arrays for absent categories.
""" + CHOOSE_PROMPT.replace("Each row may offer facts, each", "A chapter candidate may carry facts, each").replace(
    "at most 8 of the offered facts", "at most 8 of the facts of its selected candidates").replace(
    "fragments the chapter cites", "candidates you selected for it") + "\n"


def build_plan(records, *, limit=INPUT_LIMIT, order=None):
    """Index choices and attach bounded native quotes for verification.

    Fact entries of each chapter candidate are added last, within a budget of their own (`FACT_BUDGET`),
    round-robin over fragments in source order (`order` maps a fragment ID to its ordinal)."""
    indexes = {"chapters": {}, "overview": {}, "outcomes": {}, "reviewed_outcomes": set(),
               "concept_support": {}, "facts": {}}
    slots = []
    rows = []
    required_reviews = []
    optional_reviews = []
    concept_quotes = []
    for record in records:
        contribution = record.contribution
        if contribution is None:
            return None
        row = {"first": record.first, "last": record.last}
        synthesis = contribution["synthesis"]
        for key, prefix, candidates in (
            ("chapters", "c", contribution["chapters"]),
            ("overview", "s", synthesis["overview"]),
            ("outcomes", "o", synthesis.get("outcomes", [])),
        ):
            index = indexes[key]
            row[key] = []
            for candidate in candidates:
                identifier = f"{prefix}{len(index) + 1}"
                index[identifier] = candidate
                if key == "chapters":
                    rendered = {"title": candidate["title"], "summary": candidate["summary"]}
                    if candidate.get("concepts"):
                        rendered["concepts"] = [item["label"] for item in candidate["concepts"]]
                else:
                    rendered = {}
                    for field, value in candidate.items():
                        if field != "evidence":
                            rendered[field] = value["value"] if isinstance(value, dict) else value
                rendered = {"id": identifier, **rendered}
                row[key].append(rendered)
                if key == "chapters":
                    known = dict(record.facts)
                    slots.extend((rendered, sid, known[sid]) for sid in candidate.get("facts", ()) if sid in known)
                    refs = {record.evidence[ref]["quote"]: ref for ref in candidate["evidence"]}
                    concept_quotes.append((rendered, iter(refs.items())))
                if key == "outcomes" and candidate["kind"] in {"agreement", "action"}:
                    supporting_records = [candidate, *(value for value in candidate.values()
                                                       if isinstance(value, dict) and "evidence" in value)]
                    quotes = [record.evidence[ref]["quote"] for ref in _union(supporting_records, "evidence")]
                    reviews = required_reviews if _requires_quotes(candidate) else optional_reviews
                    reviews.append((rendered, list(dict.fromkeys(quotes))))
        rows.append(row)
    if not indexes["chapters"] or not indexes["overview"]:
        return None
    base = sum(len(_json_line(row)) for row in rows) + len(rows) - 1
    remaining = min(QUOTE_BUDGET, limit - base)
    remaining = _attach_outcome_quotes(required_reviews, indexes["reviewed_outcomes"], remaining)
    concept_budget = min(QUOTE_BUDGET // 2, remaining)
    available = _attach_concept_quotes(concept_quotes, indexes["concept_support"], concept_budget)
    _attach_outcome_quotes(optional_reviews, indexes["reviewed_outcomes"], remaining - (concept_budget - available))
    indexes["records_size"] = len("\n".join(_json_line(row) for row in rows))
    _attach_facts(rows, slots, indexes, order or {})
    return "\n".join(_json_line(row) for row in rows), indexes


def _attach_facts(rows, slots, indexes, order):
    """Put the facts of each chapter candidate under it, adding at most `FACT_BUDGET` characters."""
    def render(chosen):
        indexes["facts"] = {}
        for rendered, _, _ in slots:
            rendered.pop("facts", None)
        for rendered, sid, item in slots:
            if sid in chosen:
                alias = f"x{len(indexes['facts']) + 1}"
                indexes["facts"][alias] = (sid, rendered["id"])
                rendered.setdefault("facts", []).append({"id": alias, **item})
        return len("\n".join(_json_line(row) for row in rows))

    base = render(set())
    chosen = set()
    for sid in round_robin(list(dict.fromkeys(sid for _, sid, _ in slots)), order):
        if render(chosen | {sid}) - base > FACT_BUDGET:
            break
        chosen.add(sid)
    render(chosen)


def _requires_quotes(candidate):
    return candidate["kind"] == "agreement" or candidate["kind"] == "action" and not candidate.get("actor")


def _attach_outcome_quotes(reviews, reviewed, remaining):
    for candidate, quotes in reviews:
        size = len(_json_line({"source_quotes": quotes})) - 1
        if quotes and size <= remaining:
            candidate["source_quotes"] = quotes
            reviewed.add(candidate["id"])
            remaining -= size
    return remaining


def _attach_concept_quotes(chapters, index, remaining):
    # Give distinct topics an opportunity before adding several excerpts to one chapter.
    while chapters and remaining > 0:
        continued = []
        for chapter, quotes in chapters:
            pair = next(quotes, None)
            if pair is None:
                continue
            quote, ref = pair
            identifier = f"e{len(index) + 1}"
            item = {"id": identifier, "quote": quote}
            size = (len(_json_line(item)) + 1 if "concept_support" in chapter
                    else len(_json_line({"concept_support": [item]})) - 1)
            if size <= remaining:
                index[identifier] = (chapter["id"], ref)
                chapter.setdefault("concept_support", []).append(item)
                remaining -= size
            continued.append((chapter, quotes))
        chapters = continued
    return remaining


def _refused(check):
    """The step's refusal, carrying the closed code that names the failed check."""
    error = ModelError("section_map_invalid")
    error.check = check
    return error


def _union(records, key):
    return list(dict.fromkeys(value for record in records for value in record[key]))


class _Drops(dict):
    """What `restore_choices` dropped, as `{(check, field): count}` in the order it was met (SPEC-077)."""

    def add(self, check, field):
        self[(check, field)] = self.get((check, field), 0) + 1

    @property
    def total(self):
        return sum(self.values())


def _offered(ids, index, drops, field, *, why=None):
    """The IDs of `ids` that `index` offers, each once; an ID that is not offered or repeats is dropped and counted.
    `why(identifier)` may name another check for an ID that is not offered."""
    kept = []
    for identifier in ids:
        if identifier in kept:
            drops.add("repeated_candidate", field)
        elif identifier not in index:
            drops.add(why(identifier) if why else "unknown_candidate", field)
        else:
            kept.append(identifier)
    return kept


def restore_choices(answer, indexes, optional_fields):
    """Resolve selected candidate IDs to their original verified references (the choices only)."""
    return resolve_choices(answer, indexes, optional_fields)[0]


def resolve_choices(answer, indexes, optional_fields):
    """Resolve the answer's candidate IDs to their verified references, dropping what the plan did not offer.

    Returns `(choices, drops)`. An ID that was not offered or repeats within one list is dropped, and so is what
    depends only on it: a chapter left with no candidate, an overview statement left with no citation, a concept
    with no support. A foreign or repeated concept label, a foreign or repeated support ID, an agreement cited
    without reviewed quotes and an outcome that needs them without them are dropped too (SPEC-077). A candidate
    placed in two chapters still refuses (`candidate_reused`); an answer left with no chapter or no overview
    statement is refused by the guide's own minimums."""
    drops = _Drops()
    chapters = []
    used = set()
    for picked in answer["chapters"]:
        ids = _offered(picked["candidates"], indexes["chapters"], drops, "chapters")
        if used.intersection(ids):
            raise _refused("candidate_reused")
        if not ids:
            drops.add("no_candidate_left", "chapters")
            # The facts it named go with it: counted as omitted, as facts a chapter may not keep are.
            indexes["omitted_facts"] = indexes.get("omitted_facts", 0) + len(picked.get("facts", ()))
            continue
        candidates = [indexes["chapters"][identifier] for identifier in ids]
        used.update(ids)
        concepts = {}
        for candidate in candidates:
            for concept in candidate.get("concepts", []):
                concepts.setdefault(concept["label"], []).append(concept)
        chapter_support = {identifier: ref for identifier, (chapter, ref) in indexes["concept_support"].items()
                           if chapter in ids}
        facts = []
        for alias in picked.get("facts", ()):
            found = indexes.get("facts", {}).get(alias)
            if found is None or found[1] not in ids or found[0] in facts:
                indexes["omitted_facts"] = indexes.get("omitted_facts", 0) + 1
            else:
                facts.append(found[0])
        selected_concepts = []
        labels = []
        for label in picked["concepts"]:
            if label not in concepts:
                drops.add("foreign_concept", "concepts")
            elif label in labels:
                drops.add("concept_repeated", "concepts")
            else:
                labels.append(label)
                selected_concepts.append({"label": label, "evidence": _union(concepts[label], "evidence")})
        for concept in picked["grounded_concepts"]:
            label = concept["label"]
            if label in labels:
                drops.add("concept_repeated", "concepts")
                continue
            refs = []
            seen = set()
            for identifier in concept["evidence"]:
                if identifier in seen:
                    drops.add("concept_repeated", "concept_support")  # a repeated support ID: the repeat is dropped
                elif identifier not in chapter_support:
                    drops.add("foreign_support", "concept_support")
                else:
                    seen.add(identifier)
                    refs.append(chapter_support[identifier])
            if not refs:
                drops.add("no_candidate_left", "concepts")
                continue
            labels.append(label)
            selected_concepts.append({"label": label, "evidence": list(dict.fromkeys(refs))})
        chapters.append({
            "title": picked["title"], "summary": picked["summary"],
            "evidence": _union(candidates, "evidence"), "fragment_ids": _union(candidates, "fragment_ids"),
            "concepts": selected_concepts, **({"facts": facts} if facts else {}),
        })
    synthesis = answer["synthesis"]
    reviewed = indexes["reviewed_outcomes"]
    overview_index = {
        **indexes["overview"],
        **{identifier: candidate for identifier, candidate in indexes["outcomes"].items()
           if candidate["kind"] != "agreement" or identifier in reviewed},
    }
    unreviewed_agreement = lambda identifier: (  # noqa: E731
        "unreviewed_agreement" if identifier in indexes["outcomes"] else "unknown_candidate")
    overview = []
    for picked in synthesis["overview"]:
        ids = _offered(picked["candidates"], overview_index, drops, "overview", why=unreviewed_agreement)
        if not ids:
            drops.add("no_candidate_left", "overview")
            continue
        candidates = [overview_index[identifier] for identifier in ids]
        overview.append({"statement": picked["statement"], "evidence": _union(candidates, "evidence"),
                         **({"kind": picked["kind"]} if "kind" in picked else {})})
    selected = []
    for identifier in _offered(synthesis["outcomes"], indexes["outcomes"], drops, "outcomes"):
        candidate = indexes["outcomes"][identifier]
        if _requires_quotes(candidate) and identifier not in reviewed:
            drops.add("outcome_unreviewed", "outcomes")
        else:
            selected.append(candidate)
    outcomes = [{**dict.fromkeys(optional_fields), **candidate} for candidate in selected]
    return {"chapters": chapters, "synthesis": {"overview": overview, "outcomes": outcomes}}, drops
