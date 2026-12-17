"""Local, directly stated person names. An alias list alone is never a binding."""

import re

from kos_graph.extraction import scriptguard

_MARK = (r"(?:also known as|aka|a\.k\.a\.|nicknamed|также извест(?:ен|на) как|он же|она же|по прозвищу|под псевдонимом|"
         r"(?:псевдоним|прозвище|позывной|ник|pseudonym|nickname|alias|callsign)\s*[:—-]?)")
_WORD = r"[^\W\d_]+(?:-[^\W\d_]+)*"


def introduced(name, quote):
    if not re.fullmatch(rf"{_WORD}(?: +{_WORD}){{1,3}}", name):
        return None
    # The entire utterance must introduce the person. A possible role
    # after the introduction has a copula and a single noun phrase.
    first, rest = name.split(None, 1)
    tail = rf"(?:,?\s+(?:(?:is|was)\s+(?:a|an|the)\s+|[—–-]\s*){_WORD}(?:\s+{_WORD}){{0,2}})?[.!]?"
    token = rf'(?:"{_WORD}"|«{_WORD}»|“{_WORD}”|„{_WORD}“|{_WORD})'
    variants = (
        rf"{re.escape(name)}(?:\s*[,—–]\s*|\s+)(?i:{_MARK})\s+({token})",
        rf"{re.escape(name)}\s*\((?i:{_MARK})\s+({token})\)",
        rf"{re.escape(first)}\s+({token})\s+{re.escape(rest)}",
    )
    for variant in variants:
        match = re.fullmatch(variant + tail, quote.strip())
        if match:
            raw = match[1]
            nick = raw.strip('"«»“”„')
            if variant == variants[-1] and nick == raw:
                return None
            break
    else:
        return None
    if len(nick) < 3 or not nick[0].isupper() or scriptguard.scripts_differ(name, nick):
        return None
    return nick


def recover(items, index, registry, guard, log, run, labels):
    people = [i for i in items if i["kind"] == "object" and i.get("quote_found")
              and scriptguard.is_person(registry, i["type"])]
    found = 0
    for item in people:
        item.pop("explicit_nickname", None)
        name = item["name"]
        nick = introduced(name, item.get("quote_at_range") or item["quote"])
        if (not nick or item.get("partial_clause") or guard.meets(name) or guard.meets(nick)
                or item.get("quote_matches", 1) != 1):
            continue
        if any(other is not item and any(re.search(rf"\b{re.escape(nick)}\b", s, re.I)
               for s in [other["name"], *other["aliases"], other["quote"]]) for other in people):
            continue
        hits = index.strong_hits(item["type"], nick)
        target = hits[0] if len(hits) == 1 else None
        if item["match"] != "new" and (not target or labels.get(item["match"]) != target):
            continue
        if index.form_taken(nick, exclude=target) or index.shares(nick, target, item["type"], registry):
            continue
        if target:
            known = index.get(target)
            if (known.owner or known.name != nick or index.form_taken(name)
                    or not any(exact_use(source, nick) for source in index.original_items(target))
                    or any(" " in f for f in known.strong_forms()) or index.pair_targets(target)):
                continue
        elif index.form_taken(name):
            continue
        item["explicit_nickname"] = nick
        if nick not in item["aliases"]:
            item["aliases"].append(nick)
        found += 1
    log.event(6, "match", "EXPLICIT_NICKNAMES", run=run, count=found, refused=len(people) - found)


def exact_use(item, form):
    """A bare handle, loose spelling or name elsewhere cannot inherit a binding."""
    quote = item.get("quote_at_range") or item.get("quote", "")
    return not item.get("partial_clause") and item["name"].casefold() == form.casefold() and bool(
        re.search(rf"(?<![\w@#-]){re.escape(form)}(?![\w-])", quote, re.I))
