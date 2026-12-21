"""Surface forms: what the document actually says, before anything resolves it.

── The bug this file exists to fix ─────────────────────────────────────────────

The previous extraction ran the wrong way round. It walked M04's 120 concepts
and regex-matched each concept's name and aliases against the document, which
means it could only ever return things that were already in the ontology. Two
consequences, both bad, both measured before this was written:

  1. Anything the student wrote that is not an ontology concept was INVISIBLE.
     The ontology holds interview concepts - binary search, normalisation,
     asking clarifying questions - not technologies. A SKILLS line reading
     "Python, Java, C++, React, Node.js, Docker, Kubernetes, AWS, TensorFlow,
     PyTorch, PostgreSQL, MongoDB, Git, Linux" produced `parsed_skills: []`,
     byte-identical to submitting an empty string.

  2. `unresolved_skills` was structurally unreachable. Labels only entered the
     loop by coming FROM M04, and were then handed back to M04 to resolve, so
     they resolved by construction. The module's stated promise - "skills the
     ontology cannot map are kept rather than dropped" - could never fire,
     because nothing was ever detected to keep. The frontend has always had a
     hatched group ready to render those. It has never had one to render.

So extraction now reads the document first and resolves second, which is the
order the specification describes and the only order in which "we could not
map this" is a thing the module is able to say.

── Ambiguity, and why single words are treated differently ─────────────────────

Scanning prose for ontology aliases is still useful - a project bullet saying
"using dynamic programming" is real evidence - but 25 of the ontology's aliases
are also ordinary English words. Measured against the live ontology, the old
scan produced:

    "Full stack developer. Class of 2026. Worked within the scope of a team."
        -> Classes and Objects, Functions and Scope, Stacks

    "A solid communicator who avoids guessing."
        -> SOLID Principles, Handling What You Don't Know

Those are not near-misses; they are requirements invented out of adjectives,
and downstream they would become interview questions. The rule here is
structural rather than a hand-maintained blocklist that drifts as the ontology
grows: a MULTI-WORD alias may match anywhere, because "dynamic programming" in
running text means what it says, while a SINGLE-WORD alias that is also an
everyday English word may only be matched where the document is enumerating -
inside a skills or requirements list, where "stack" is a claim and not an
adjective.
"""

from __future__ import annotations

import re
from typing import Any

from ai_core.concepts import normalise_alias

from backend_M01_Resume_Ingestion import headings
from backend_M01_Resume_Ingestion.normalise import key as skill_key

#: Longer than this and it is a sentence, not a skill. Five words admits
#: "object oriented programming in java" and rejects a project bullet.
MAX_WORDS = 5

#: Headings that introduce an enumeration. The list is deliberately about the
#: SHAPE of the document rather than about any one resume template - every one
#: of these is a word that means "what follows is a list".
#:
#: It lives in `headings.py` and is shared with the section segmenter. It used
#: to be a private copy here, and the two drifted: "COMPUTER PROFICIENCY",
#: "AREAS OF INTEREST" and "RELEVANT COURSEWORK" were in neither, and adding
#: them to only one would have produced the subtler half of the bug - the
#: section labelled correctly and every skill under it invisible, because
#: nothing told this file that a list followed.
_HEADINGS: tuple[str, ...] = tuple(sorted(headings.ENUMERATING, key=lambda h: -len(h)))

#: A heading is the whole line ("SKILLS"), or a label with an explicit
#: separator ("Required: Python, SQL"). Without the separator requirement,
#: "Preferred candidates will have a degree" parses as a list of one skill
#: called "candidates will have a degree".
#:
#: Longest-first alternation, because Python's `|` is first-match-wins: with
#: "skills" ahead of "technical skills", `Technical Skills` matched the shorter
#: branch and the line failed the anchor.
_HEADING_RE = re.compile(
    r"^\s*(?:[-*•·]\s*)?(" + "|".join(re.escape(h) for h in _HEADINGS) + r")"
    r"\s*(?:[:–\-]\s*(.*))?\s*$",
    re.IGNORECASE,
)

#: Commas, semicolons, pipes and bullets separate list items. NOT the forward
#: slash: "CI/CD" and "TCP/IP" are single names far more often than
#: "React/Angular" is two, and a wrong split is a fabricated skill.
#: A sentence boundary ends a list item too - "SQL and data structures. Docker
#: is a plus" is two requirements. Matched as a period FOLLOWED BY SPACE, so
#: "Node.js", "B.Tech" and ".NET" survive intact.
_DELIMITERS = re.compile(r"[,;|•·]|\.\s+")

#: "strong Python" is a claim about Python. Strip the adverbial run-up so the
#: label that reaches the resolver is the thing being claimed.
_LEADING_NOISE = re.compile(
    r"^(?:and|or|either|both|any\s+of|one\s+of|at\s+least|with|in|using|strong|"
    r"solid|good|excellent|basic|advanced|"
    # "deep knowledge of Python" is a run-up; "Deep Learning" is the skill. Bare, "deep" cut it down to "Learning".
    r"deep(?=\s+(?:knowledge|understanding|expertise|experience|grasp|familiarity))|"
    r"working|solid\s+grasp\s+of|hands[-\s]?on|proficiency\s+(?:in|with)|"
    r"proficient\s+(?:in|with)|experience\s+(?:with|in|of)|familiarity\s+with|"
    r"knowledge\s+of|understanding\s+of|exposure\s+to|expertise\s+in|"
    r"comfortable\s+with|fluent\s+in|grasp\s+of|"
    # "programming skills in Java", "coding background with Python". The run-up
    # is about the student's relationship to the thing; the thing is the label.
    r"(?:\w+\s+)?skills?\s+(?:in|with)|(?:\w+\s+)?background\s+(?:in|with))\s+",
    re.IGNORECASE,
)

_TRAILING_NOISE = re.compile(
    r"\s*(?:\((?:optional|preferred|a\s+plus|nice\s+to\s+have|good\s+to\s+have)\)|"
    r"is\s+a\s+plus|a\s+plus|is\s+required|required|preferred|optional|"
    r"is\s+a\s+must|a\s+must|etc\.?|and\s+more|or\s+similar|or\s+equivalent)\s*$",
    re.IGNORECASE,
)

#: A line ending in a hyphen is a word the page layout broke in half.
#:
#: A PDF wraps "Multi-modal Learning" at the hyphen it already had, and the two
#: halves arrive as two lines. Split on the line break they become two skills —
#: "Multi-" and "modal Learning" — and both are then read back to the student
#: as things they claimed. That is the read-back contradicting their own
#: document, which is the failure this module cares most about, and it is
#: invisible from the outside: three plausible-looking chips where the resume
#: has two.
#:
#: Only rejoined when the next line CONTINUES a word — it begins lower-case,
#: with no bullet glyph in front of it. A list item that genuinely ends in a
#: hyphen is followed by a capital or a bullet, and joining those would invent
#: a skill rather than repair one.
_WRAPPED_WORD = re.compile(r"-\s*$")
_CONTINUES_A_WORD = re.compile(r"^[a-z]")

#: Leading bullet glyphs and trailing punctuation, stripped.
#:
#: The leading dot is conditional: `.NET` keeps it, `. NET` does not. A dot
#: bound directly to a word is part of the name, and handing the student back
#: "NET" when they wrote ".NET" is the read-back contradicting their own
#: document — the failure this module cares most about. The golden set does not
#: catch this on its own, because `normalise_alias` folds the dot away and the
#: two forms compare equal; only the surface string differs, and the surface
#: string is what they see.
_PUNCT_EDGES = re.compile(r"^(?:[\s\-–•·:;]|\.(?![A-Za-z0-9]))+|[\s.:;,]+$")

#: Eligibility, not skill. "Must have 2+ years" and "B.Tech with 7.0 CGPA" are
#: real requirements and they belong in a structured eligibility field - which
#: is a separate, unbuilt FR. Filing them under skills would put a number the
#: ontology can never resolve into the "we could not map this" list forever.
_ELIGIBILITY = re.compile(
    r"\b\d+\s*\+?\s*(?:years?|yrs?|months?)\b|\bcgpa\b|\bb\.?\s?tech\b|"
    r"\bdegree\b|\bmust\s+have\b|\bminimum\b|\bgraduat\w*\b|\bbatch\s+of\b",
    re.IGNORECASE,
)

#: Fragments that are never a skill however they are punctuated.
_NOISE_FORMS = frozenset(
    {"", "etc", "and", "or", "others", "more", "n a", "na", "tbd", "various", "any"}
)

#: Ontology aliases that are also ordinary English. A single-word alias in this
#: set is only trusted inside an enumeration, never in running prose. Derived
#: from the live 120-concept ontology and kept a little wider than today's
#: collisions, so a new alias does not silently start matching adjectives.
_COMMON_ENGLISH = frozenset(
    """
    solid class classes scope stack stacks interface interfaces grid certificate
    guessing pace precision security functions keys memory state search sort merge
    views tables lists sets processes joins extends array arrays heap heaps
    structuring threads tuning exceptions tries pointers index indexes scheduling
    """.split()
)


def prose_safe_alias(alias: str) -> bool:
    """May this alias be matched in running prose, or only inside a list?

    Multi-word aliases carry their own disambiguation. Single words do not, and
    the everyday ones are how "a solid communicator" became a SOLID Principles
    requirement.
    """
    normalised = normalise_alias(alias)
    if not normalised:
        return False
    if " " in normalised:
        return True
    return normalised not in _COMMON_ENGLISH


_BRACKETED = re.compile(r"^[\[(]\s*([^\[\]()]+?)\s*[\])]$")

#: Function words that a split can leave on their own ("at" from "at least", "to" from "up to").
_STOP_WORDS = frozenset("a an at by for from in into of on or the to with as is are be".split())

#: A figure from a bullet ("98.4% precision)"), not a name.
_PERCENT = re.compile(r"\d\s*%")


def _clean(fragment: str) -> str:
    """One raw list item to the label a resolver should be asked about."""
    text = _PUNCT_EDGES.sub("", fragment)
    # "[GitHub]" is a link label on the contact line, not a skill in brackets.
    text = _BRACKETED.sub(r"\1", text)
    # Repeat: "strong hands-on experience with Python" peels one layer per pass.
    for pattern in (_LEADING_NOISE, _TRAILING_NOISE):
        while True:
            stripped = pattern.sub("", text).strip()
            if stripped == text:
                break
            text = stripped
    return _PUNCT_EDGES.sub("", text).strip()


def _acceptable(label: str) -> bool:
    if normalise_alias(label) in _NOISE_FORMS:
        return False
    if _ELIGIBILITY.search(label):
        return False
    # A measurement, or half of a parenthesis: a fragment of a sentence, not a skill.
    if _PERCENT.search(label) or label.count("(") != label.count(")"):
        return False
    words = label.split()
    if len(words) == 1 and words[0].lower() in _STOP_WORDS:
        return False
    if not words or len(words) > MAX_WORDS:
        return False
    # A fragment with no letters at all is a date, a percentage or a phone
    # number that survived the split.
    return any(ch.isalpha() for ch in label)


def _split_conjunctions(label: str) -> list[str]:
    """ "SQL and data structures" -> the whole, plus each side.

    Both are kept. Which one survives is decided after resolution, by the
    caller, because "Transactions and ACID" is a real concept name and
    "SQL and data structures" is two - and only the resolver knows which.
    """
    parts = re.split(r"\s+(?:and|or)\s+", label, flags=re.IGNORECASE)
    if len(parts) < 2:
        return []
    # Cleaned BEFORE the length cap. "programming skills in Java" is four words
    # and was dropped for it; the four words are a run-up to one, and peeling
    # the run-up first is the difference between reading Java and losing it.
    cleaned = [_clean(part) for part in parts]
    return [part for part in cleaned if part and len(part.split()) <= 3]


def _rejoin_wrapped(lines: list[str]) -> list[str]:
    """Put back together a word the page layout broke across two lines.

    The hyphen is KEPT. A resume PDF wrapping at a hyphen the author already
    typed is far commoner than true typographic hyphenation, and "Multimodal
    Learning" is a different string from the one on the page — handing that
    back is the same class of error as splitting it, just quieter.
    """
    out: list[str] = []
    for line in lines:
        if out and _WRAPPED_WORD.search(out[-1]) and _CONTINUES_A_WORD.match(line.strip()):
            out[-1] = out[-1].rstrip() + line.strip()
            continue
        out.append(line)
    return out


def _list_lines(text: str) -> list[str]:
    """The lines of the document that are enumerating something."""
    lines = _rejoin_wrapped(text.splitlines())
    out: list[str] = []
    in_list = False

    for line in lines:
        if not line.strip():
            in_list = False
            continue

        heading = _HEADING_RE.match(line)
        if heading:
            remainder = (heading.group(2) or "").strip()
            if remainder:
                # "Required: Python, SQL" - the list is on the heading line.
                # Under an open list this is one category among siblings
                # ("Libraries: OpenCV" between "Programming:" and "Databases:"),
                # so the list stays open: closing it here dropped every
                # category line after the first one that happened to be a
                # known heading.
                out.append(remainder)
            else:
                # "SKILLS" alone - the list is on the lines that follow.
                in_list = True
            continue

        if in_list:
            if _ends_list(line):
                in_list = False
                continue
            # "Databases: PostgreSQL, Redis" - the label names the category,
            # the items are the skills. Kept, it glued itself to the first
            # item and "Programming: Python" resolved to nothing.
            line = _without_category(line)
            # A prose bullet under a skills heading is still prose; a line with
            # no delimiter and more than MAX_WORDS words is a sentence.
            if _DELIMITERS.search(line) or len(line.split()) <= MAX_WORDS:
                out.append(line)
            else:
                in_list = False

    return out


#: How sure the heading lookup must be that a line is another section's title before the skills list stops there.
_HEADING_ENDS_LIST = 0.6

#: "Frameworks & Tools: React, Git". A short label, a colon, then the items.
#: No dot in the label, so "e.g.:" and "Node.js: Express" are left alone.
_CATEGORY_LABEL = re.compile(
    r"^\s*(?:[-*•·]\s*)?(?P<label>[A-Za-z][A-Za-z&/+\- ]*?)\s*:\s+(?P<items>\S.*)$"
)


def _without_category(line: str) -> str:
    """The items of a "Category: a, b, c" line, or the line unchanged."""
    match = _CATEGORY_LABEL.match(line)
    if match and len(match.group("label").split()) <= 4:
        return match.group("items")
    return line


def _ends_list(line: str) -> bool:
    """A line that is another section's heading ("EXPERIENCE", "Projects").

    Needed now that a category line no longer closes the list: the list must
    still stop where the next section starts, or that section's title is read
    as one more skill.
    """
    found = headings.lookup(line)
    # 0.6 is what a heading with an ampersand scores ("ACHIEVEMENTS & CERTIFICATIONS"). Held to 0.85 it did not end
    # the list, and everything under it was read as skills: "Presented DRISHTI at ICTIS 2026" became a chip
    # (20 Dec live run, row 8). No skill is named like a section.
    #
    # The lookup is fuzzy, and a plain list ("CI/CD, TCP/IP, Node.js") scores 0.6 as a "summary" heading. A line
    # that is delimited into items is a list, never a title, so only the lower score is held to that.
    if found is None or found[0] == "skills":
        return False
    return found[1] >= 0.85 or (found[1] >= _HEADING_ENDS_LIST and not _DELIMITERS.search(line))


def extract_surface_forms(text: str) -> list[str]:
    """Every skill-shaped phrase the document actually contains, in order.

    These are the STUDENT'S words, not the ontology's. Some will resolve to a
    concept and some will not, and the ones that do not are the whole point:
    they are what `unresolved_skills` was always meant to hold.
    """
    seen: set[str] = set()
    forms: list[str] = []

    def add(label: str) -> None:
        cleaned = _clean(label)
        if not _acceptable(cleaned):
            return
        # `skill_key`, not `normalise_alias`: the latter strips punctuation, so
        # a SKILLS line reading "C, C++, C#" deduplicated to a single entry and
        # two of the three languages vanished from the student's own read-back.
        dedup = skill_key(cleaned)
        if dedup in seen:
            return
        seen.add(dedup)
        forms.append(cleaned)

    for line in _list_lines(text):
        for fragment in _DELIMITERS.split(line):
            cleaned = _clean(fragment)
            if _acceptable(cleaned):
                add(cleaned)
                for part in _split_conjunctions(cleaned):
                    add(part)
                continue

            # Too long to BE a label, which does not mean it contains none.
            # "Programming skills in Java and Python" cleans to six words,
            # `_acceptable` refuses it for the cap, and both languages the
            # student listed went with it — their own skills line, extracting
            # nothing, with no error anywhere.
            #
            # A part rescued this way must look like a NAME, because this is
            # also where prose lives: splitting a resume bullet on "and" cuts
            # it into pieces short enough to pass the cap, and "enjoys
            # mentoring juniors" became a skill in M02 before this guard went
            # in. A skill we missed is visible to the student as a thin list;
            # one we invented becomes an interview question about something
            # they never claimed, and §6.4's whole point is that the second is
            # far worse.
            for part in _split_conjunctions(cleaned):
                if any(character.isupper() for character in part):
                    add(part)

    return forms


def scan_prose(text: str, concepts: list[dict[str, Any]]) -> set[str]:
    """Concept names whose name or an unambiguous alias appears in the text.

    This is the old behaviour, kept because it is genuinely useful, minus the
    part that invented requirements out of adjectives.
    """
    found: set[str] = set()

    for concept in concepts:
        name = concept.get("name") or ""
        candidates = [name, *concept.get("aliases", [])]
        for candidate in candidates:
            if not candidate or not prose_safe_alias(candidate):
                continue
            if any(_names_it(text, hit) for hit in _whole_word_hits(text, candidate)):
                found.add(name)
                break

    return found


def _whole_word_hits(text: str, candidate: str) -> list[re.Match[str]]:
    return list(re.finditer(rf"\b{re.escape(candidate)}\b", text, flags=re.IGNORECASE))


def _names_it(text: str, hit: re.Match[str]) -> bool:
    """Is this occurrence the concept, or an ordinary word that shares its name?

    "cut average queue time from 12 to 4 minutes" made Queues a skill, and the
    tailoring then told the student to write "Data Structures" in place of
    "queue" (21 Dec live run, rows 49 and 53). A one-word match written in
    lower case and followed straight away by another content word is that
    word's modifier ("queue time", "stack trace"), not the thing itself. Read
    from the sentence, not from a list of words: "Redis caching for the menu"
    and "used a queue to" still count, and so does a name the student
    capitalised ("Docker containers").
    """
    word = hit.group(0)
    if " " in word.strip() or any(character.isupper() for character in word):
        return True
    following = re.match(r"\s+([A-Za-z][\w+#.-]*)", text[hit.end() :])
    if following is None:
        return True
    return following.group(1).lower() in _STOP_WORDS


def _contains_phrase(haystack: str, needle: str) -> bool:
    """Does `needle` appear in `haystack` as whole words?

    A raw `needle in haystack` was the test here, and it deletes a student's
    skills. `normalise_alias` strips punctuation and lowercases, so "SQL"
    becomes `sql` — and `"sql" in "nosql"` is True. The moment SQL resolves,
    NoSQL is dropped from the resume as redundant, and the student is told
    they listed one database when they listed two.

    Short aliases make it worse in proportion to how short they are: "C++"
    normalises to the single letter `c`, which is inside almost every phrase in
    English, and "R" and "Go" likewise. The offline table holds five multi-word
    concepts so nothing short has ever resolved locally — but M04's real
    ontology is not the offline table, and this runs against M04.

    Found in M02 on 2026-08-27, where splitting "Java/Python/C++" put a
    one-letter alias into `resolved` for the first time and a whole requirement
    vanished from the response with no error anywhere. Same function, copied.
    """
    hay = haystack.split()
    need = needle.split()
    if not need or len(need) > len(hay):
        return False
    return any(hay[index : index + len(need)] == need for index in range(len(hay) - len(need) + 1))


def drop_redundant(unresolved: list[str], resolved: list[str]) -> list[str]:
    """Remove a conjunction phrase once its parts are carrying the meaning.

    `_split_conjunctions` deliberately keeps the whole phrase AND its parts,
    because only the resolver can tell "Transactions and ACID" (one concept)
    from "SQL and data structures" (two). Once it has spoken, a long phrase
    that is fully represented by shorter entries is noise on the student's
    screen - "Docker and Kubernetes" next to "Docker" and "Kubernetes" reads
    as a parser stutter rather than as two requirements.

    Two ways a phrase becomes redundant:

      · it contains a label that resolved, so the resolved one is the claim;
      · every one of its conjunction parts is present in its own right.
    """
    kept: list[str] = []
    resolved_keys = [normalise_alias(r) for r in resolved]
    all_keys = {normalise_alias(x) for x in [*resolved, *unresolved]}

    for label in unresolved:
        key = normalise_alias(label)

        if any(r and r != key and _contains_phrase(key, r) for r in resolved_keys):
            continue

        parts = [normalise_alias(p) for p in _split_conjunctions(label)]
        if parts and all(p in all_keys for p in parts):
            continue

        kept.append(label)

    return kept
