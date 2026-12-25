"""M01 — Resume Ingestion & Claim Extraction.

The rule this module lives under is Rule 2: a missing input narrows the SCOPE
of what we show, never the quality, and never silently. Applied here that
means one thing above all — **a skill id we guessed offline must never be
indistinguishable from one M04 resolved.** Downstream, an id is a licence to
test the student on it; handing over an unconfirmed one and saying nothing is
how a fabricated concept ends up in a real interview.

── The pipeline, and where each stage lives ───────────────────────────────────

    upload → intake → layout → segment → entities → claims
           → scoring → probes → red flags → confirmation → commit

    intake, layout      documents.py    (PDF, DOCX, columns, OCR, reading order)
    injection filter    safety.py       (§6.7, before anything reads the text)
    segment             claims.segment
    entities            entities.py
    skills              extract.py + skills.py
    claims → flags      claims.py
    corrections, diff   revisions.py
    events              events.py

This file is the HTTP surface and the order of those calls, and as little else
as it can manage.

── One ordering decision worth stating ────────────────────────────────────────

Contact extraction and injection scanning both run on the ORIGINAL text, and
everything after them runs on the redacted copy. Redaction masks in place and
preserves length, so every offset is identical either way — but `SourceSpan`
carries a verbatim slice, and a slice taken from the original would put the
student's email address inside the contact section's span. FR-1.17 is about
what leaves this module, and a span is a thing that leaves this module.
"""

import json
import logging
import math
import re
import time
import urllib.error
import urllib.request
import uuid
from copy import deepcopy
from datetime import UTC, date, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from ai_core import service
from ai_core.concepts import normalise_alias
from ai_core.dependencies import DependencyRegistry, DependencyStatus
from ai_core.guard import candidate_guard, require_candidate, require_role
from ai_core.identity import Principal, Role
from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
    status,
)
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from backend_M01_Resume_Ingestion import (
    config,
    crypto,
    documents,
    library,
    llm,
    normalise,
    objectstore,
    retention,
    safety,
    unused,
)
from backend_M01_Resume_Ingestion import probes as probe_gen
from backend_M01_Resume_Ingestion import skills as skills_mod
from backend_M01_Resume_Ingestion.models import (
    LibraryItem,
    LibrarySynced,
    Resume,
    ResumeContact,
    ResumeCorrection,
    ResumeOut,
)

from .claims import (
    ResumeClaim,
    extract_claims,
    extract_contact,
    find_red_flags,
    redact,
    segment,
    verify_spans,
)
from .documents import IntakeError
from .entities import extract_entities
from .erase import erase as erase_candidate_rows
from .events import ResumeEvent, emit
from .extract import drop_redundant, extract_surface_forms, scan_prose
from .retention import Disclosure, ShareGrant
from .review import ResumeReview, build_review
from .revisions import ALLOWED as ALLOWED_CORRECTIONS
from .revisions import apply_correction, diff_claims
from .rewrite import RewriteSuggestion, suggest_grounded
from .storage import get_bytes as source_bytes
from .storage import put as store_artifact
from .storage import put_bytes as store_source
from .tailor import TailoredResume, TailoredRevision

log = logging.getLogger("uvicorn.error")


def get_db():
    from backend_M01_Resume_Ingestion.app import engine

    with Session(engine) as session:
        yield session


def enforce_access(request: Request, session: Session = Depends(get_db)) -> Principal | None:
    """Who is asking, and may they have what this route is about?

    Declared once, on the ROUTER, so it runs on every endpoint in this module
    including the ones nobody has written yet. A per-route check is one
    somebody omits on the sixteenth endpoint, and the sixteenth endpoint is the
    one that leaks.

    **The check itself is Platform_Core's** (`candidate_guard`, v0.11.0) since
    2026-10-02. This module wrote its own copy first — so did M02 and M06,
    before Platform_Core had one — and copies drift. What stays here is the one
    thing only M01 knows: which student a resume belongs to.

    Three shapes of candidate-scoped route, all covered:

      /resumes/{resume_id}/...      the resume names its candidate
      /resumes/candidate/{id}       the path names the candidate
      ?candidate_id=…               the query names them (the guard, v0.11.0)

    Meta routes name nobody and are not gated — `/deps`, `/capabilities` and
    `/quality` are about the deployment, not about a student. `/quality` in
    particular is aggregate by construction.

    Ingest names the candidate in the BODY, which this cannot see, so `_ingest`
    checks it with `require_candidate` — a stated gap rather than a found one.
    """

    def owner(resume_id: str) -> str | None:
        # `get_db`, not a session of its own. A second engine here bypassed the
        # dependency override every test installs, so the check ran against a
        # database with no tables in it — and the first symptom was forty-six
        # unrelated tests failing on "no such table: resumes".
        try:
            resume = session.get(Resume, uuid.UUID(str(resume_id)))
        except ValueError:
            return None
        # Unknown: not this dependency's job to 404, and refusing here would
        # leak which ids exist to a caller who may not see any of them.
        return str(resume.candidate_id) if resume is not None else None

    principal = candidate_guard({"resume_id": owner})(request)
    _note_use(request, session, principal)
    return principal


def _note_use(request: Request, session: Session, principal: Principal | None) -> None:
    """The student, or an interview acting for them, asked for one of their resumes by name:
    that is using it, and its 12 months start again (`unused.py`). Staff looking is not."""
    named = request.path_params.get("resume_id")
    if named is None or principal is None or principal.role is not Role.student or request.method == "DELETE":
        return
    try:
        resume = session.get(Resume, uuid.UUID(str(named)))
    except ValueError:
        return
    if resume is not None and principal.is_self(str(resume.candidate_id)):
        unused.mark_used(session, resume)


router = APIRouter(
    prefix="/v1",
    tags=["M01 Resume Ingestion"],
    dependencies=[Depends(enforce_access)],
)

_MANIFEST = Path(__file__).resolve().parents[2] / "module.json"


@lru_cache(maxsize=1)
def dependency_registry() -> DependencyRegistry:
    """Built once, not per call.

    The registry caches probe results for ~30s. Rebuilding it inside every
    helper threw that cache away and re-probed M04 twice per ingest, so the
    cache existed but never hit.
    """
    if not _MANIFEST.exists():
        return DependencyRegistry()
    return DependencyRegistry.from_manifest(_MANIFEST)


def _m04_url(path: str) -> str | None:
    """M04's URL for `path`, or None when M04 is not usable right now.

    Probes first: `is_available` is cached, the call is not, and asking a dead
    port twice per ingest costs a socket timeout each time.
    """
    deps = dependency_registry()
    dep = deps.get("M04")
    if dep is None or not dep.base_url or not deps.is_available("M04"):
        return None
    return f"{dep.base_url.rstrip('/')}{path}"


def get_m04_concepts() -> list[dict[str, Any]]:
    url = _m04_url("/v1/concepts")
    if url is None:
        return []
    try:
        with urllib.request.urlopen(url, timeout=2.0) as response:
            return json.loads(response.read()).get("concepts", [])
    except Exception:
        return []


def resolve_labels(labels: list[str]) -> dict[str, str | None]:
    """label -> concept_id as M04 resolves it. `None` means M04 could not."""
    if not labels:
        return {}
    url = _m04_url("/v1/concepts/resolve")
    if url is None:
        return {label: None for label in labels}
    try:
        req = urllib.request.Request(
            url,
            data=json.dumps({"labels": labels}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=2.0) as response:
            return json.loads(response.read()).get("resolved", {})
    except Exception:
        return {label: None for label in labels}


#: About sixty pages: far past any resume, and a bound on the work one request
#: can ask of the parser. Past it the request is refused (422) rather than read.
RAW_TEXT_LIMIT = 200_000


class ResumeIngestIn(BaseModel):
    candidate_id: uuid.UUID
    raw_text: str = Field(max_length=RAW_TEXT_LIMIT)


#: Enough ontology to be useful with M04 down, and small enough that nobody
#: mistakes it for the ontology. Every response records which one was used.
FALLBACK_CONCEPTS: list[dict[str, Any]] = [
    {"name": "Dynamic Programming", "aliases": ["DP", "dynamic programming"]},
    {"name": "Recursion", "aliases": ["recursion"]},
    {"name": "Hashing", "aliases": ["hashing", "hash map", "hashmap"]},
    {"name": "SQL", "aliases": ["sql", "sql_basics"]},
    {"name": "Transactions", "aliases": ["transactions", "transactions_acid"]},
]

FALLBACK_RESOLUTIONS = {
    "dynamic programming": "concept:dynamic_programming",
    "recursion": "concept:recursion",
    "hashing": "concept:hashing",
    "sql": "concept:sql_basics",
    "transactions": "concept:transactions_acid",
}


@router.get("/deps", response_model=list[DependencyStatus], tags=["meta"])
def dependency_health() -> list[DependencyStatus]:
    """Which upstream modules are up, and what breaks when they are not.

    Answers "why did my resume come back with no concepts?" in one request
    instead of a console dig.
    """
    return dependency_registry().statuses(force=True)


@router.get("/capabilities", tags=["meta"])
def capabilities() -> dict[str, Any]:
    """What this deployment can actually read (FR-1.1, FR-1.16).

    The upload screen asks before it renders a control. A dropzone that accepts
    a PDF on a server with no PDF library is a control that looks live and does
    nothing, which reads as a broken product rather than an unfinished one —
    and §2.4 lists exactly that as a quit trigger.
    """
    have_pdf = _module_available("pymupdf")
    return {
        "accepts": {
            "text/plain": True,
            "application/pdf": have_pdf,
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document": (
                _module_available("docx")
            ),
        },
        "ocr": documents.ocr_available(),
        # §6.7's model tier. Reported for the same reason `accepts` is: a
        # student whose questions read as generic should be able to find out
        # that generation is off, rather than concluding the product is thin.
        "generation": llm.status(),
        "max_bytes": config.MAX_UPLOAD_BYTES,
        "max_pages": config.MAX_PAGES,
        "parser_version": config.PARSER_VERSION,
        # The paste path has no dependency on any of the above and is why every
        # named intake error points at it (§10).
        "always_available": ["text/plain"],
    }


def _module_available(name: str) -> bool:
    import importlib.util

    return importlib.util.find_spec(name) is not None


# ---------------------------------------------------------------------------
#  Ingest
# ---------------------------------------------------------------------------


def _ingest(
    session: Session,
    candidate_id: uuid.UUID,
    document: documents.Document,
    *,
    filename: str | None = None,
    principal: Principal | None = None,
    source: bytes | None = None,
) -> Resume:
    """The pipeline, once, for a document that has already been read.

    Both entry points — multipart upload and pasted text — land here, so the
    paste path exercises the same extraction as the upload path rather than a
    simplified one. What you fix in isolation is what students get.

    ── The one authorisation check `enforce_access` cannot do ──────────────────

    Every other route names its candidate in the PATH, so the router-level
    dependency resolves it and refuses before a handler runs. Ingest names it
    in the BODY, which a dependency reading `request.path_params` cannot see —
    so it is checked here, at the only place both entry points pass through.

    Without it a student could upload a resume AS somebody else: not a read
    leak, a write one, and the more surprising of the two.
    """
    require_candidate(principal, candidate_id)

    started = time.perf_counter()
    original = document.text

    # ------------------------------------------------------------------
    #  EC-1.8 — the same bytes for the same candidate is not a new resume.
    #  "Students re-upload the same file constantly" (§6.1). Returning the
    #  existing parse also returns their corrections, which is the behaviour
    #  they expect and the cheapest possible parse.
    # ------------------------------------------------------------------
    digest = _digest(original)
    existing = session.exec(
        select(Resume)
        .where(Resume.candidate_id == candidate_id)
        .where(Resume.content_sha256 == digest)
    ).first()
    if existing is not None:
        unused.mark_used(session, existing)
        # A row read before the FILE was kept (FR-1.2 landed later) has no
        # original, so it can never show its page. The same document arriving
        # again IS that original: attach it rather than discard it, so that
        # re-uploading is how such a student gets the page view back. Only for
        # the same kind of file — a DOCX with the same text is not the PDF.
        expired_pdf = existing.mime == "application/pdf" and retention.raw_pdf_expired(existing.created_at.date())
        if source and not existing.source_sha256 and existing.mime == document.mime and not expired_pdf:
            suffix = "pdf" if document.mime == "application/pdf" else "docx"
            existing.source_sha256, existing.source_uri = store_source(
                source, suffix=suffix, candidate_id=str(candidate_id)
            )
            session.add(existing)
        # Uploading a version again is choosing it: it becomes the current
        # resume, as any upload does (EC-1.9). Reusing the row without that
        # left the student's newer resume current — and once two rows were
        # active at the same time, which every "the student's resume" reader
        # then answered differently.
        if not existing.is_active and existing.parse_status != "failed":
            for previous in session.exec(
                select(Resume).where(Resume.candidate_id == candidate_id).where(Resume.is_active)
            ).all():
                previous.is_active = False
                session.add(previous)
            existing.is_active = True
            session.add(existing)
        # A row from before the library existed is read into it the first
        # time its document arrives again. Once only: `sync` is a no-op after.
        if existing.parse_status == "ready":
            library.sync(session, existing)
        emit(
            session,
            "reused",
            resume_id=existing.id,
            candidate_id=candidate_id,
            reused_blob=1,
            duration_ms=int((time.perf_counter() - started) * 1000),
        )
        session.commit()
        session.refresh(existing)
        return existing

    concepts = get_m04_concepts()
    scanned_against = "m04" if concepts else "offline_lexicon"
    if not concepts:
        concepts = FALLBACK_CONCEPTS

    # ------------------------------------------------------------------
    #  §6.7 — the document is untrusted, and it is neutralised BEFORE any
    #  stage reads it. Homoglyph folding first, because a Cyrillic о inside
    #  "ignore previous instructions" is the cheapest way past a regex.
    #  Both transformations preserve length, so no offset moves.
    # ------------------------------------------------------------------
    folded = safety.normalise_homoglyphs(original)
    findings = safety.scan(folded)
    scrubbed = safety.neutralise(folded, findings)

    # ------------------------------------------------------------------
    #  Read the document, THEN resolve. The order is the whole fix. The
    #  previous version walked the ontology and matched it against the text,
    #  so a skill the ontology had never heard of could not be seen at all:
    #  a fourteen-technology SKILLS line returned exactly what an empty
    #  string returned, and `unresolved_skills` could never hold anything a
    #  student had actually written. See extract.py.
    # ------------------------------------------------------------------
    surface_forms = extract_surface_forms(scrubbed)

    # Concepts named in running prose rather than listed — "using dynamic
    # programming" in a project bullet is real evidence. Ambiguous one-word
    # aliases are excluded there, which is what stops "a solid communicator"
    # from becoming a SOLID Principles claim.
    prose_hits = scan_prose(scrubbed, concepts)

    labels: list[str] = []
    seen: set[str] = set()
    for label in [*surface_forms, *sorted(prose_hits)]:
        # Punctuation-preserving, so "C", "C++" and "C#" stay three labels.
        dedup = normalise.key(label)
        if dedup and dedup not in seen:
            seen.add(dedup)
            labels.append(label)

    resolved = resolve_labels(labels)

    concepts_by_label: dict[str, str] = {}
    concept_source: dict[str, str] = {}
    unresolved: list[str] = []
    #: surface form -> the canonical spelling the alias table recognised. Kept
    #: even when nothing resolved: "we know what you meant, we just do not know
    #: which concept it is" is a more useful thing to show than silence, and it
    #: collapses five spellings of Kubernetes into one review-queue entry.
    canonical_of: dict[str, str] = {}
    for label in labels:
        concept_id = resolved.get(label)
        if concept_id:
            concepts_by_label[label] = str(concept_id)
            concept_source[label] = "m04"
            continue
        # M04 could not resolve it. Before giving up, run §6.4's own ladder
        # over the curated alias table: exact, then the short-token guard, then
        # fuzzy. That is what turns "reactjs", "k8s", "postgres" and "Kubernets"
        # into names rather than into permanent unmapped-queue entries.
        match = normalise.resolve(label)
        canonical = match.canonical

        # A canonical NAME is not a concept id. Ask M04 about the canonical form
        # too — a student's "k8s" may be unresolvable while "Kubernetes" is not.
        if canonical and canonical != label:
            confirmed = resolved.get(canonical) or resolve_labels([canonical]).get(canonical)
            if confirmed:
                concepts_by_label[label] = str(confirmed)
                concept_source[label] = match.method if match.method in {"alias_fuzzy", "embedding"} else "m04"
                canonical_of[label] = canonical
                continue

        guess = None if match.method == "embedding" else FALLBACK_RESOLUTIONS.get(normalise_alias(canonical or label))
        if guess:
            # Usable, and marked. M04 has not confirmed this id exists.
            concepts_by_label[label] = guess
            concept_source[label] = "offline_fallback"
            if canonical:
                canonical_of[label] = canonical
        else:
            unresolved.append(label)
            if canonical and match.method != "embedding":
                # Unmapped, but not unrecognised: we know what the student
                # meant, only not which concept it is. The read-back can show
                # the canonical spelling and the ontology review queue gets one
                # entry for "Kubernetes" rather than five for its spellings.
                canonical_of[label] = canonical

    unresolved = drop_redundant(unresolved, list(concepts_by_label))
    # What the student wrote, mapped or not, in the order they wrote it. The
    # read-back screen splits these on `resolved_concepts` membership and
    # renders the remainder in its own hatched group.
    parsed = [label for label in labels if label in concepts_by_label or label in unresolved]

    # ------------------------------------------------------------------
    #  The artifact, and the copy anything is allowed to look at (FR-1.17)
    # ------------------------------------------------------------------
    contact = extract_contact(scrubbed)
    redacted = redact(scrubbed, contact)
    # Immutable and content-addressed (FR-1.2). Same bytes, same object. The
    # ORIGINAL is what is stored: a span has to stay re-verifiable against the
    # artifact it was extracted from, and neutralisation is a display concern.
    digest, storage_uri = store_artifact(original, candidate_id=str(candidate_id))

    # And the FILE, when there was one (FR-1.2).
    #
    # The line above stores the extracted TEXT under the digest of that text.
    # That is a derivative, so "keyed by SHA-256 of contents" was true of the
    # wrong artifact and the upload itself was discarded — which is why §8.3's
    # highlight over the original page could not be built: there was no page.
    source_sha256 = ""
    source_uri = ""
    if source:
        suffix = "pdf" if document.mime == "application/pdf" else "docx"
        source_sha256, source_uri = store_source(
            source, suffix=suffix, candidate_id=str(candidate_id)
        )

    resume = Resume(
        candidate_id=candidate_id,
        raw_text=original,
        redacted_text=redacted,
        content_sha256=digest,
        storage_uri=storage_uri,
        source_sha256=source_sha256,
        source_uri=source_uri,
        parsed_skills=parsed,
        resolved_concepts=concepts_by_label,
        concept_source=concept_source,
        unresolved_skills=unresolved,
        canonical_skills=canonical_of,
        scanned_against=scanned_against,
        filename=filename,
        mime=document.mime,
        page_count=document.page_count,
        parser_version=config.PARSER_VERSION,
        ocr_used=document.ocr_used,
        language=document.language,
        language_confidence=document.language_confidence,
        columns=document.columns,
        column_confidence=document.column_confidence,
        injections_removed=len(findings),
        parse_notes=list(document.notes),
    )

    # ------------------------------------------------------------------
    #  Sections, claims, probes, flags (FR-1.5, FR-1.8, FR-1.9, FR-1.10,
    #  FR-1.13). Everything runs on the redacted copy; see the module
    #  docstring for why that is not the same as running on the original.
    # ------------------------------------------------------------------
    sections = segment(
        redacted,
        resume.id,
        geometry=document,
        confidence_penalty=document.confidence_penalty,
        unmasked=scrubbed,
    )

    def concepts_for(bullet: str) -> tuple[list[str], list[str]]:
        """Which already-resolved skills this bullet actually mentions.

        Reuses the resolution done above rather than asking M04 again per
        bullet: the labels are the same strings, and a resume with twenty
        bullets should not be twenty round trips.
        """
        # Word boundaries, not substrings: "sql" is inside "PostgreSQL", and
        # a probe that asks "how did you implement SQL?" about a bullet that
        # said Postgres reads as though the system was not listening.
        hit_labels = [
            lab
            for lab in concepts_by_label
            if re.search(rf"\b{re.escape(lab)}\b", bullet, re.IGNORECASE)
        ]
        return hit_labels, [concepts_by_label[lab] for lab in hit_labels]

    claim_models = extract_claims(
        redacted,
        resume.id,
        sections,
        concepts_for=concepts_for,
        geometry=document,
        unmasked=scrubbed,
    )
    # §6.5.4: never store a claim whose span does not resolve. AC-1.1 is the
    # gate; this is the code that makes it true rather than hoped for.
    claim_models = verify_spans(redacted, claim_models)

    # §6.7's model tier, over the top of the ladder that already ran.
    #
    # After `verify_spans` on purpose: a claim whose span did not resolve was
    # already dropped, so no model time is spent writing questions about a
    # bullet that will not be stored. With no key this is a no-op and every
    # claim keeps the deterministic probes it already has.
    probes_generated = probe_gen.enrich(claim_models, concepts_by_label=concepts_by_label)

    flags = find_red_flags(
        redacted,
        claim_models,
        resume.id,
        today=datetime.now(UTC).date(),
        listed_concepts=[concepts_by_label[lab] for lab in concepts_by_label],
    )

    mentions = skills_mod.find_mentions(
        redacted,
        parsed,
        resume.id,
        sections,
        resolved=concepts_by_label,
        sources=concept_source,
    )

    resume.sections = [s.model_dump(mode="json") for s in sections]
    resume.claims = [c.model_dump(mode="json") for c in claim_models]
    resume.red_flags = [f.model_dump(mode="json") for f in flags]
    resume.skill_mentions = [m.model_dump(mode="json") for m in mentions]
    resume.entities = extract_entities(redacted, sections).model_dump(mode="json")

    # A parse we are not confident in is not `ready` — it is a proposal the
    # student has to look at (§2.3 Screen 3). Saying so in `parse_status` is
    # what lets the confirmation screen ask rather than skim, and EC-1.1 and
    # EC-1.2 both land here.
    if (
        document.ocr_used
        or document.language not in {"en", "unknown"}
        or resume.column_confidence < config.COLUMN_CONFIDENCE_WARN_BELOW
        or (sections and max(s.confidence for s in sections) < 0.5)
    ):
        resume.parse_status = "needs_review"

    # ------------------------------------------------------------------
    #  Corrections are ground truth (FR-1.12). Re-applied here, before the
    #  row is written, so a student who fixed a mis-read heading once does
    #  not fix it again on every upload of the same file.
    # ------------------------------------------------------------------
    prior = session.exec(
        select(ResumeCorrection)
        .where(ResumeCorrection.candidate_id == candidate_id)
        .where(ResumeCorrection.content_sha256 == digest)
    ).all()
    reapplied = 0
    for correction in prior:
        applied, _ = apply_correction(
            resume.sections,
            resume.claims,
            resume.parsed_skills,
            resume.unresolved_skills,
            resume.resolved_concepts,
            target=correction.target,
            target_id=correction.target_id,
            field=correction.field,
            value=correction.new_value,
        )
        reapplied += int(applied)

    # ------------------------------------------------------------------
    #  EC-1.9 — a new version does not replace the old one. The previous
    #  row stays, with its claims, so progress tracking survives a rewrite
    #  and the diff has something to diff against.
    # ------------------------------------------------------------------
    for previous in session.exec(
        select(Resume).where(Resume.candidate_id == candidate_id).where(Resume.is_active)
    ).all():
        previous.is_active = False
        session.add(previous)

    resume.parse_ms = int((time.perf_counter() - started) * 1000)

    session.add(resume)
    session.add(
        ResumeContact(
            resume_id=resume.id,
            candidate_id=candidate_id,
            # FR-1.17's "encrypted column". Separation stops PII reaching a
            # screen or a model; this is what somebody holding a copy of the
            # database file can read.
            emails=crypto.encrypt_all(contact.emails),
            phones=crypto.encrypt_all(contact.phones),
            links=crypto.encrypt_all(contact.links),
        )
    )
    safety.record(session, findings, resume_id=resume.id, candidate_id=candidate_id)

    bands = [c["risk_band"] for c in resume.claims]
    emit(
        session,
        "ingested",
        resume_id=resume.id,
        candidate_id=candidate_id,
        chars=len(original),
        lines=original.count(chr(10)) + 1,
        sections=len(resume.sections),
        claims=len(resume.claims),
        probes=sum(len(c["probes"]) for c in resume.claims),
        # How many claims a model wrote questions for. Zero is the
        # normal answer with no key, and telling those two apart is
        # what makes "why are my questions generic?" answerable.
        probes_generated=probes_generated,
        red_flags=len(resume.red_flags),
        skills_found=len(resume.parsed_skills),
        skills_mapped=len(resume.resolved_concepts),
        skills_unmapped=len(resume.unresolved_skills),
        scanned_against=scanned_against,
        risk_strong=bands.count("strong"),
        risk_vague=bands.count("vague"),
        risk_risky=bands.count("risky"),
        corrections=reapplied,
        stored=1,
        duration_ms=resume.parse_ms,
    )

    # Its items into the student's library — kept when this resume is deleted,
    # and there to pick from for the next one. Only a parse we trust: one that
    # `needs_review` is read when the student confirms it.
    if resume.parse_status == "ready":
        library.sync(session, resume)

    session.commit()
    session.refresh(resume)
    return resume


def _digest(text: str) -> str:
    from .storage import digest_of

    return digest_of(text)


@router.post("/resumes", response_model=ResumeOut, status_code=status.HTTP_201_CREATED)
async def upload_resume(
    candidate_id: uuid.UUID = Form(...),
    file: UploadFile = File(...),
    session: Session = Depends(get_db),
    principal: Principal | None = Depends(enforce_access),
):
    """A PDF or DOCX upload (§7, FR-1.1).

    Synchronous rather than the spec's `202 {resume_id, status}` + worker. The
    whole pipeline is deterministic and runs in single-digit milliseconds on
    pasted text and well inside FR-1.18's budget on a real PDF; a queue would
    add a moving part, a failure mode and a polling loop to buy nothing. The
    SSE endpoint below still exists, because §2.3 Screen 2 is about what the
    student is told while waiting, and that is true at 300 ms as much as at
    25 s — it just has less to narrate.
    """
    data = await file.read()
    try:
        document = documents.parse(data, file.filename)
    except IntakeError as error:
        # A named error with the always-works path in it (§2.4, §10) — AND a
        # persisted row saying what happened.
        #
        # §10's last line is "Everything fails → `parse_status=failed`". Raising
        # only, as this did, left `parse_status` and `parse_error` declared on
        # the table and written by nothing: a student whose upload failed three
        # times in a row left no trace at all, so "which file types are actually
        # failing for real students" was a question the data could not answer.
        _record_failure(session, candidate_id, error, filename=file.filename)
        raise HTTPException(
            status_code=error.status,
            detail={"code": error.code, "message": error.message, "fallback": "text"},
        ) from error
    return ResumeOut.of(
        _ingest(
            session,
            candidate_id,
            document,
            filename=file.filename,
            principal=principal,
            source=data,
        )
    )


def _record_failure(
    session: Session,
    candidate_id: uuid.UUID,
    error: IntakeError,
    *,
    filename: str | None,
) -> None:
    """A parse that never started, on the record (§10).

    Deliberately not `is_active`: a failed upload must not supersede the resume
    the student already has working. It carries no text, because there was none
    we could read — only what was tried and why it stopped.
    """
    resume = Resume(
        candidate_id=candidate_id,
        raw_text="",
        redacted_text="",
        content_sha256=_digest(f"failed:{filename}:{error.code}"),
        filename=filename,
        parse_status="failed",
        parse_error=f"{error.code}: {error.message}",
        parser_version=config.PARSER_VERSION,
        is_active=False,
    )
    session.add(resume)
    emit(
        session,
        "failed",
        resume_id=resume.id,
        candidate_id=candidate_id,
        chars=0,
    )
    session.commit()


@router.post("/resumes/from-text", response_model=ResumeOut, status_code=status.HTTP_201_CREATED)
def ingest_from_text(
    payload: ResumeIngestIn,
    session: Session = Depends(get_db),
    principal: Principal | None = Depends(enforce_access),
):
    """The always-works fallback (§7, §10).

    No file, no PDF library, no OCR. Every named intake error above points a
    student here, so this path must never be the one that is broken.
    """
    return ResumeOut.of(
        _ingest(
            session,
            payload.candidate_id,
            documents.from_text(payload.raw_text),
            principal=principal,
        )
    )


@router.post("/resumes/ingest", response_model=ResumeOut, status_code=status.HTTP_201_CREATED)
def ingest_resume(
    payload: ResumeIngestIn,
    session: Session = Depends(get_db),
    principal: Principal | None = Depends(enforce_access),
):
    """This module's original name for `/resumes/from-text`.

    Kept because M02 and the frontend already call it. §7 names the other one,
    so both exist and neither is a redirect — a 307 through a POST loses the
    body in enough HTTP clients to be worth two lines instead.
    """
    return ingest_from_text(payload, session, principal)


# ---------------------------------------------------------------------------
#  Reading
# ---------------------------------------------------------------------------


@router.get("/resumes/{resume_id}", response_model=ResumeOut)
def get_resume(resume_id: uuid.UUID, session: Session = Depends(get_db)):
    resume = session.get(Resume, resume_id)
    if not resume:
        raise HTTPException(status_code=404, detail="Resume not found")
    return ResumeOut.of(resume)


@router.get("/resumes/candidate/{candidate_id}", response_model=list[ResumeOut])
def get_resumes_by_candidate(candidate_id: uuid.UUID, session: Session = Depends(get_db)):
    rows = session.exec(
        select(Resume).where(Resume.candidate_id == candidate_id).order_by(Resume.created_at.desc())  # type: ignore[attr-defined]
    ).all()
    due = {
        use.resume_id: use.delete_on
        for use in session.exec(
            select(unused.ResumeUse).where(unused.ResumeUse.candidate_id == candidate_id)
        ).all()
    }
    return [ResumeOut.of(r, delete_on=due.get(r.id)) for r in rows]


@router.get("/resumes/{resume_id}/claims")
def list_claims(
    resume_id: uuid.UUID,
    band: str | None = Query(None, pattern="^(strong|vague|risky)$"),
    session: Session = Depends(get_db),
):
    """The Claim Map (§7, §2.3 Screen 4).

    Ordered by `prominence × risk_score`, which is §6.6's whole argument for
    prominence: *"A vague bullet buried at the bottom of page 2 is not a risk.
    A vague bullet that is the first line of the first project is a serious
    risk, because it is what the interviewer reads first."*  The first element
    of this list is the "one thing to fix first" card, and it is returned
    separately so a client cannot disagree about which one that is.
    """
    resume = _require(session, resume_id)
    claims = [c for c in resume.claims if band is None or c["risk_band"] == band]
    claims.sort(key=lambda c: c.get("prominence", 0) * c.get("risk_score", 0), reverse=True)

    counts = {name: 0 for name in ("strong", "vague", "risky")}
    for claim in resume.claims:
        counts[claim["risk_band"]] = counts.get(claim["risk_band"], 0) + 1

    risky = [c for c in resume.claims if c["risk_band"] == "risky"]
    risky.sort(key=lambda c: c.get("prominence", 0) * c.get("risk_score", 0), reverse=True)

    return {
        "resume_id": str(resume.id),
        "claims": claims,
        "counts": counts,
        "total": len(resume.claims),
        # §2.3: "Bullet 3 in Crop Disease Detection. It's your most prominent
        # claim and your least defensible one."
        "fix_first": risky[0] if risky else None,
    }


@router.get("/resumes/{resume_id}/red-flags")
def list_red_flags(resume_id: uuid.UUID, session: Session = Depends(get_db)):
    """§6.8 — deterministic rules only, and none of them accuse."""
    resume = _require(session, resume_id)
    flags = resume.red_flags
    order = {"serious": 0, "notable": 1, "info": 2}
    return {
        "resume_id": str(resume.id),
        "red_flags": sorted(flags, key=lambda f: order.get(f.get("severity", "info"), 3)),
        "counts": {
            severity: sum(1 for f in flags if f.get("severity") == severity)
            for severity in ("serious", "notable", "info")
        },
    }


@router.get("/resumes/{resume_id}/review", response_model=ResumeReview)
def review_resume(resume_id: uuid.UUID, session: Session = Depends(get_db)) -> ResumeReview:
    """The review: every check, each line that fails one, and the document as
    edited so far (2026-10-04, `review.py`).

    Counts, never a total — §15 decision 1. Contact details are checked for
    PRESENCE only: the encrypted lists are counted, never decrypted, so this
    route releases nothing the contact route guards.
    """
    resume = _require(session, resume_id)
    contact = session.get(ResumeContact, resume_id)
    return build_review(
        resume_id=str(resume.id),
        filename=resume.filename,
        text=resume.redacted_text,
        sections=resume.sections,
        claims=resume.claims,
        red_flags=resume.red_flags,
        skill_mentions=resume.skill_mentions,
        has_original=bool(resume.source_sha256) and resume.mime == "application/pdf"
        and not retention.raw_pdf_expired(resume.created_at.date()),
        contact={
            "email": bool(contact and contact.emails),
            "phone": bool(contact and contact.phones),
        },
    )


@router.get("/resumes/{resume_id}/skills")
def list_skill_mentions(resume_id: uuid.UUID, session: Session = Depends(get_db)):
    """Skill mentions with their context (§5, §6.4, FR-1.7).

    `unmapped` is returned as its own list rather than filtered out. §6.4:
    *"The unmapped queue is a feature, not debt — it is how the ontology learns
    what students actually write."*
    """
    resume = _require(session, resume_id)
    mentions = [skills_mod.SkillMention(**m) for m in resume.skill_mentions]
    summary = skills_mod.SkillSummary.of(mentions)
    return {
        "resume_id": str(resume.id),
        "scanned_against": resume.scanned_against,
        "mentions": [m.model_dump(mode="json") for m in mentions],
        "mapped": summary.mapped,
        "unmapped": summary.unmapped,
        "claimed_use": summary.claimed_use,
        "unmapped_queue": skills_mod.unmapped_report(mentions),
    }


@router.get("/resumes/{resume_id}/contact", response_model=ResumeContact, tags=["pii"])
def get_resume_contact(resume_id: uuid.UUID, session: Session = Depends(get_db)):
    """The contact block, released deliberately (FR-1.17).

    Its own route, its own tag, and not a field on the resume — so "who saw
    the student's phone number" is answerable from an access log rather than
    from reading every caller of the resume endpoint.
    """
    contact = session.get(ResumeContact, resume_id)
    if not contact:
        raise HTTPException(status_code=404, detail="Resume not found")

    # Decrypted here and only here — the single route that deliberately
    # releases the contact block. Returned as a copy so the decrypted values
    # cannot be flushed back to the row by a later commit in this session.
    return ResumeContact(
        resume_id=contact.resume_id,
        candidate_id=contact.candidate_id,
        emails=crypto.decrypt_all(contact.emails),
        phones=crypto.decrypt_all(contact.phones),
        links=crypto.decrypt_all(contact.links),
        created_at=contact.created_at,
    )


@router.get("/resumes/{resume_id}/stream", tags=["meta"])
def stream_progress(resume_id: uuid.UUID, session: Session = Depends(get_db)):
    """Stage-by-stage progress for §2.3 Screen 2.

    *"Parsing takes 8-25 seconds. A spinner for 25 seconds feels broken. So we
    narrate, and each line appears as its stage actually completes."*

    The parse here is synchronous and already finished by the time anyone can
    subscribe, so this REPLAYS the stages from what the row actually records —
    section count, claim count, whether OCR ran — rather than inventing a
    timeline. That distinction matters: a progress bar that animates over work
    that is not happening is the theatre §2.3 is warning about. When the
    pipeline grows a worker, this endpoint changes and its consumers do not.
    """
    resume = _require(session, resume_id)

    stages = [
        ("intake", f"Read {_count(resume.page_count, 'page')}" if resume.page_count else "Read your text"),
        (
            "layout",
            "Read this from an image" if resume.ocr_used else f"Found {_count(resume.columns, 'column')}",
        ),
        ("segment", f"Found {_count(len(resume.sections), 'section')}"),
        ("entities", _entities_detail(resume)),
        ("claims", f"Extracted {_count(len(resume.claims), 'claim')}"),
        ("scoring", _band_detail(resume)),
        (
            "probes",
            f"Prepared {_count(sum(len(c.get('probes', [])) for c in resume.claims), 'question')}",
        ),
        ("flags", f"Checked for {_count(len(resume.red_flags), 'thing')} worth knowing"),
    ]

    def events():
        total = len(stages)
        for index, (stage, detail) in enumerate(stages, start=1):
            payload = {
                "stage": stage,
                "status": "done",
                "detail": detail,
                "progress": round(index / total, 2),
            }
            yield f"data: {json.dumps(payload)}\n\n"
        yield (
            "data: "
            + json.dumps(
                {
                    "stage": "complete",
                    "status": "done",
                    "detail": f"Done in {resume.parse_ms} ms",
                    "progress": 1.0,
                    "parse_status": resume.parse_status,
                }
            )
            + "\n\n"
        )

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _count(n: int, noun: str) -> str:
    """"1 page", "3 pages" — the narration read "Read 1 page(s)" (2026-10-29)."""
    return f"{n} {noun}{'' if n == 1 else 's'}"


def _entities_detail(resume: Resume) -> str:
    entities = resume.entities or {}
    return (
        f"Recognised {_count(len(entities.get('education', [])), 'qualification')} "
        f"and {_count(len(entities.get('roles', [])), 'role')}"
    )


def _band_detail(resume: Resume) -> str:
    risky = sum(1 for c in resume.claims if c.get("risk_band") == "risky")
    return f"{_count(len(resume.claims), 'claim')} scored, {risky} {'looks' if risky == 1 else 'look'} risky"


def _require(session: Session, resume_id: uuid.UUID) -> Resume:
    resume = session.get(Resume, resume_id)
    if not resume:
        raise HTTPException(status_code=404, detail="Resume not found")
    return resume


# ---------------------------------------------------------------------------
#  Corrections (FR-1.11, FR-1.12)
# ---------------------------------------------------------------------------


class CorrectionIn(BaseModel):
    """One field, on one target, set to one value.

    Deliberately not a patch document. A student correcting a section kind and
    a claim's text in one request would land as one audit row covering two
    disagreements, and AC-1.7 counts disagreements.
    """

    target: str  # "section" | "claim" | "skill"
    target_id: str
    field: str
    value: str | None = None


def _apply(
    session: Session,
    resume: Resume,
    target: str,
    target_id: str,
    field: str,
    value: str | None,
) -> Resume:
    # DEEP copies, and the depth matters. A shallow `list(resume.sections)`
    # holds the same dict objects, so editing one mutates the loaded value in
    # place — and the rebind that follows then assigns a list EQUAL to what is
    # already there. SQLAlchemy emits no UPDATE for an unchanged attribute, so
    # the correction applied, returned 201, and silently did not persist.
    sections = deepcopy(resume.sections)
    claims = deepcopy(resume.claims)
    parsed = list(resume.parsed_skills)
    unresolved = list(resume.unresolved_skills)
    resolved = dict(resume.resolved_concepts)
    entities = deepcopy(resume.entities)

    applied, old_value = apply_correction(
        sections,
        claims,
        parsed,
        unresolved,
        resolved,
        target=target,
        target_id=target_id,
        field=field,
        value=value,
        entities=entities,
    )
    if not applied:
        raise HTTPException(
            status_code=422,
            detail=f"Cannot set {target}.{field}. Correctable: {ALLOWED_CORRECTIONS}",
        )

    resume.sections = sections
    resume.claims = claims
    resume.parsed_skills = parsed
    resume.unresolved_skills = unresolved
    resume.resolved_concepts = resolved
    resume.entities = entities

    # A corrected bullet is a different claim, so it is re-scored rather than
    # left carrying the score of the text it replaced (§8.3: "Editing a bullet
    # re-scores only that claim"). `user_edited` stays true either way.
    if target == "claim" and field == "text":
        _rescore(resume, target_id)
        library.reword(session, resume, old_value or "", value or "")

    session.add(resume)
    session.add(
        ResumeCorrection(
            resume_id=resume.id,
            candidate_id=resume.candidate_id,
            content_sha256=resume.content_sha256,
            target=target,
            target_id=target_id,
            field=field,
            old_value=old_value,
            new_value=value,
        )
    )
    emit(
        session,
        "corrected",
        resume_id=resume.id,
        candidate_id=resume.candidate_id,
        corrections=1,
    )
    session.commit()
    session.refresh(resume)
    return resume


def _rescore(resume: Resume, claim_id: str) -> None:
    """Re-run the four axes for one edited claim, in place.

    Only that claim: §8.3 asks for a re-score in under 500 ms, and re-parsing
    the document to change one bullet would also discard every other correction
    the student has made in this session.
    """
    from .claims import band, extract_quantifiers, has_link, score_claim

    claims = deepcopy(resume.claims)
    for claim in claims:
        if str(claim.get("id")) != claim_id:
            continue
        text = claim.get("text") or ""
        # A link still on the line reads as a masked run here; the original says it is one.
        written = resume.raw_text[claim["span"]["start"] : claim["span"]["end"]] if _MASK in text else ""
        quantifiers = extract_quantifiers(text, claim["span"]["start"], resume.id)
        concept_ids = [
            cid
            for label, cid in resume.resolved_concepts.items()
            if re.search(rf"\b{re.escape(label)}\b", text, re.IGNORECASE)
        ]
        scores = score_claim(
            text,
            quantifiers=quantifiers,
            concepts=concept_ids,
            has_link=has_link(text) or has_link(written),
            prominence=claim.get("prominence", 0.5),
            today=datetime.now(UTC).date(),
        )
        claim.update(scores)
        claim["risk_band"] = band(scores["risk_score"])
        claim["subject_concepts"] = concept_ids
        claim["quantifiers"] = [q.model_dump(mode="json") for q in quantifiers]
        break
    resume.claims = claims


@router.post(
    "/resumes/{resume_id}/corrections",
    response_model=ResumeOut,
    status_code=status.HTTP_201_CREATED,
)
def correct_resume(
    resume_id: uuid.UUID,
    payload: CorrectionIn,
    session: Session = Depends(get_db),
):
    """The student overrules the parser (FR-1.12).

    Applied immediately and logged permanently. The log is what makes AC-1.7
    answerable — "edit rate > 40% means the parser needs work" needs every
    correction still on disk, not a field that quietly became right.
    """
    resume = _require(session, resume_id)
    return ResumeOut.of(
        _apply(session, resume, payload.target, payload.target_id, payload.field, payload.value)
    )


class FieldPatch(BaseModel):
    field: str
    value: str | None = None


@router.patch("/resumes/{resume_id}/sections/{section_id}", response_model=ResumeOut)
def patch_section(
    resume_id: uuid.UUID,
    section_id: str,
    payload: FieldPatch,
    session: Session = Depends(get_db),
):
    """§7 — a section the parser labelled wrong (FR-1.11)."""
    resume = _require(session, resume_id)
    return ResumeOut.of(
        _apply(session, resume, "section", section_id, payload.field, payload.value)
    )


@router.patch("/resumes/{resume_id}/claims/{claim_id}", response_model=ResumeOut)
def patch_claim(
    resume_id: uuid.UUID,
    claim_id: str,
    payload: FieldPatch,
    session: Session = Depends(get_db),
):
    """§7 — a bullet the student rewrote (FR-1.11). Re-scored on the way through."""
    resume = _require(session, resume_id)
    return ResumeOut.of(_apply(session, resume, "claim", claim_id, payload.field, payload.value))


class DatePatch(BaseModel):
    """A date range the student is correcting, written the way they write it."""

    value: str | None = None


@router.patch("/resumes/{resume_id}/dates/{index}", response_model=ResumeOut)
def patch_date(
    resume_id: uuid.UUID,
    index: int,
    payload: DatePatch,
    session: Session = Depends(get_db),
):
    """§2.3 Screen 3's fourth editable target (FR-1.11).

    "Sections, bullets, skills, and dates" — dates were the one thing a student
    could not fix, and a mis-read date drives both the timeline-gap flag and
    `recency`. An empty value strikes a range the parser invented.

    The typed value goes through the same parser that read the document, so a
    422 here means "I could not read that as a date range", not "rejected".
    """
    resume = _require(session, resume_id)
    return ResumeOut.of(_apply(session, resume, "entity", str(index), "dates", payload.value))


class SkillPatch(BaseModel):
    label: str
    present: bool = True


@router.post("/resumes/{resume_id}/skills", response_model=ResumeOut)
def patch_skill(
    resume_id: uuid.UUID,
    payload: SkillPatch,
    session: Session = Depends(get_db),
):
    """§7 — add or remove a skill (FR-1.11).

    An added skill lands in `unresolved_skills`, never in `resolved_concepts`.
    M01 does not get to mint a concept_id: a student typing "Kubernetes" is a
    claim about their resume, not a statement that the ontology has a concept
    for it, and inventing one here is how a fabricated id reaches M05.
    """
    resume = _require(session, resume_id)
    return ResumeOut.of(
        _apply(
            session,
            resume,
            "skill",
            payload.label,
            "present",
            "true" if payload.present else "false",
        )
    )


@router.delete("/resumes/{resume_id}/claims/{claim_id}", response_model=ResumeOut)
def delete_claim(
    resume_id: uuid.UUID,
    claim_id: str,
    session: Session = Depends(get_db),
):
    """Remove a claim the student says is not theirs (EC-1.17).

    *"User deletes every claim in the editor — allowed; product continues
    resume-free."*  Routed through the correction log like every other
    disagreement rather than as a bare delete, because a student striking a
    claim we invented is the most informative correction there is and AC-1.7
    should count it.
    """
    resume = _require(session, resume_id)
    return ResumeOut.of(_apply(session, resume, "claim", claim_id, "present", "false"))


@router.post("/resumes/{resume_id}/confirm", response_model=ResumeOut)
def confirm_resume(resume_id: uuid.UUID, session: Session = Depends(get_db)):
    """The student has been through the confirmation pass (§2.3 Screen 3, §7).

    *"We do not silently trust the parse."*  Until this is called the parse is
    a proposal; after it, it is a reading the student has signed off, and
    downstream modules can tell those apart. Idempotent — confirming twice is
    a double-click, not an error.
    """
    resume = _require(session, resume_id)
    if not resume.confirmed:
        resume.confirmed = True
        resume.confirmed_at = datetime.now(UTC)
        if resume.parse_status in {"ready", "needs_review"}:
            resume.parse_status = "ready"
        session.add(resume)
        if resume.parse_status == "ready":
            library.sync(session, resume)
        corrections = session.exec(
            select(ResumeCorrection).where(ResumeCorrection.resume_id == resume_id)
        ).all()
        emit(
            session,
            "confirmed",
            resume_id=resume.id,
            candidate_id=resume.candidate_id,
            claims=len(resume.claims),
            # AC-1.7 watches this: "> 40% means the parser needs work". It is
            # only answerable if the count is recorded at the moment the
            # student said they were done looking.
            corrections=len(corrections),
        )
        session.commit()
        session.refresh(resume)
    return ResumeOut.of(resume)


@router.get("/resumes/{resume_id}/corrections", response_model=list[ResumeCorrection])
def list_corrections(resume_id: uuid.UUID, session: Session = Depends(get_db)):
    """Every time the parser was overruled on this resume."""
    return session.exec(
        select(ResumeCorrection).where(ResumeCorrection.resume_id == resume_id)
    ).all()


# ---------------------------------------------------------------------------
#  Rewrite (FR-1.19)
# ---------------------------------------------------------------------------


@router.post("/resumes/{resume_id}/claims/{claim_id}/rewrite", response_model=RewriteSuggestion)
def rewrite_claim(
    resume_id: uuid.UUID,
    claim_id: str,
    session: Session = Depends(get_db),
):
    """A STAR shape for a weak bullet (FR-1.19, §15 decision 2).

    On request only, and it changes nothing. *"A resume the student didn't
    write is a resume they can't defend, which is the exact failure this module
    exists to prevent."*  The response is a skeleton with the student's own
    facts left as blanks, plus what is missing and what to fix first.
    """
    resume = _require(session, resume_id)
    raw = next((c for c in resume.claims if str(c.get("id")) == claim_id), None)
    if raw is None:
        raise HTTPException(status_code=404, detail="Claim not found on this resume")

    claim = ResumeClaim(**raw)
    labels = [
        label
        for label in resume.resolved_concepts
        if re.search(rf"\b{re.escape(label)}\b", claim.text, re.IGNORECASE)
    ]
    return suggest_grounded(claim, concept_labels=labels)


class DrillHandoff(BaseModel):
    """What happens when a student presses "Practise defending this".

    Always answers. §7 lists `POST .../drill` as *"creates a 2-min defend
    session (M6)"*, and M06 does not exist yet — so this returns either the
    session M06 created or a stated reason there is none, and never a 502.

    Rule 2, at the one place a student is most likely to meet it: a missing
    module removes a FEATURE, never the page, and never silently.
    """

    claim_id: str
    #: The questions the drill would put to them. Present either way — they are
    #: already on the card, and a student who cannot start a drill can still
    #: read what they would be asked and answer it out loud.
    questions: list[str]
    available: bool
    session_id: str | None = None
    #: Where to go when there is a session. M06 owns the URL shape.
    session_url: str | None = None
    needs_module: str | None = None
    #: The sentence from `module.json`, written to be shown to a student.
    explanation: str | None = None


@router.post("/resumes/{resume_id}/claims/{claim_id}/drill", response_model=DrillHandoff)
def start_drill(
    resume_id: uuid.UUID,
    claim_id: str,
    session: Session = Depends(get_db),
):
    """§2.3 Screen 5, §7, and the module's own KPI.

    AC-1.8: *"% of users who run ≥1 defend drill from the Claim Map ≥ 35% —
    this is the module's real KPI."*  §13 is blunter still: *"The KPI to
    actually watch is AC-1.8. Parsing accuracy is a means; a student running a
    drill because they saw a risky claim is the outcome."*

    Until this existed the Claim Map ended in a cul-de-sac — the only actions on
    a risky card were "rewrite" and "edit" — and the KPI had no numerator at
    all. Not "below target": unmeasurable.

    The SESSION needs M06 and M06 is not built. The affordance does not, and
    §2.4's quit-trigger table answers *"nothing to do next"* with *"every risky
    claim has a 2-minute drill button"*.
    """
    resume = _require(session, resume_id)
    raw = next((c for c in resume.claims if str(c.get("id")) == claim_id), None)
    if raw is None:
        raise HTTPException(status_code=404, detail="Claim not found on this resume")

    claim = ResumeClaim(**raw)
    questions = [probe.question for probe in claim.probes]

    deps = dependency_registry()
    dep = deps.get("M06")
    if dep is None or not dep.base_url or not deps.is_available("M06"):
        return DrillHandoff(
            claim_id=claim_id,
            questions=questions,
            available=False,
            needs_module="M06",
            explanation=(
                dep.on_missing
                if dep is not None and dep.on_missing
                else "Practising a claim needs M06 Mock Interview Engine, which is not running."
            ),
        )

    # M06 is up. It owns the session; M01 hands over the claim and its ladder
    # and does not model what a round looks like.
    try:
        request = urllib.request.Request(
            f"{dep.base_url.rstrip('/')}/v1/drills",
            data=json.dumps(
                {
                    "candidate_id": str(resume.candidate_id),
                    "source_module": "M01",
                    "claim_id": claim_id,
                    "claim_text": claim.text,
                    "probes": [
                        {"depth": p.depth, "question": p.question, "expects": p.expects}
                        for p in claim.probes
                    ],
                }
            ).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                # M06 gates every candidate-scoped route on `ai_core.identity`
                # and refuses an anonymous caller — rightly: a drill is about
                # one student's resume claim. There is no `service` role and
                # this does not invent one; it forwards the student, exactly as
                # M02 does when it calls this module.
                "X-Role": "student",
                "X-Candidate-Id": str(resume.candidate_id),
            },
        )
        request.add_unredirected_header(service.HEADER, service.secret())
        with urllib.request.urlopen(request, timeout=5.0) as response:
            body = json.loads(response.read())
    except urllib.error.HTTPError as exc:
        if exc.code != 409:
            log.info("M01 drill handoff to M06 failed: %s", exc)
            return _drill_refused(claim_id, questions)
        # 2026-10-22: M06 answers 409 when the student already has an
        # interview open. That is not the engine refusing the drill, and
        # saying so sent students looking for a fault; it names the interview
        # to finish, and links to it.
        live = None
        try:
            live = (json.loads(exc.read() or b"{}").get("detail") or {}).get("session_id")
        except (ValueError, AttributeError):
            live = None
        return DrillHandoff(
            claim_id=claim_id,
            questions=questions,
            available=False,
            needs_module=None,
            session_id=live,
            session_url=f"/mock/{live}" if live else None,
            explanation=(
                "You have an interview in progress. Finish or end it, then start the drill — "
                "the questions are below in the meantime."
            ),
        )
    except Exception as exc:  # noqa: BLE001 - an upstream that fails degrades
        log.info("M01 drill handoff to M06 failed: %s", exc)
        return _drill_refused(claim_id, questions)

    emit(
        session,
        "drill_started",
        resume_id=resume.id,
        candidate_id=resume.candidate_id,
        probes=len(questions),
    )
    session.commit()

    return DrillHandoff(
        claim_id=claim_id,
        questions=questions,
        available=True,
        session_id=str(body.get("session_id") or body.get("id") or ""),
        session_url=body.get("url") or body.get("session_url"),
    )


def _drill_refused(claim_id: str, questions: list[str]) -> DrillHandoff:
    return DrillHandoff(
        claim_id=claim_id,
        questions=questions,
        available=False,
        needs_module="M06",
        explanation=(
            "The interview engine is running but did not accept the drill. "
            "The questions are below — they are the same ones it would ask."
        ),
    )


class ResumePage(BaseModel):
    """One page of the original, and the size its boxes are measured in.

    `SourceSpan.bbox` is in PDF points against this page, so a client that
    wants to draw a highlight over the rendered image needs both numbers to
    scale by. Returning them is what stops the frontend hardcoding 72dpi.
    """

    page: int
    width: float
    height: float


@router.get("/resumes/{resume_id}/pages", response_model=list[ResumePage], tags=["meta"])
def list_pages(resume_id: uuid.UUID, session: Session = Depends(get_db)):
    """The pages of the original document, with their size in points.

    Empty for the paste path, which never had a page. §8.2's `PdfHighlightViewer`
    row asks for *"Original not available (pasted text)"* as a real state rather
    than an error, and an empty list is how a client knows to show it.
    """
    resume = _require(session, resume_id)
    document = _source_document(resume)
    if document is None:
        return []
    return [
        ResumePage(page=index + 1, width=width, height=height)
        for index, (width, height) in enumerate(document["sizes"])
    ]


@router.get("/resumes/{resume_id}/pages/{page}", tags=["meta"])
def render_page(
    resume_id: uuid.UUID,
    page: int,
    zoom: float = Query(2.0, ge=1.0, le=4.0),
    session: Session = Depends(get_db),
):
    """The page as a PNG, with the contact block painted out.

    ── Why this renders on the server (FR-1.17) ────────────────────────────────

    §8.1 names a `PdfHighlightViewer` and the obvious build is pdf.js over the
    original bytes. That cannot happen: the original is the UNREDACTED
    artifact, and handing it to a browser is handing back the exact document
    the contact isolation exists to keep in one place. A student's phone number
    would leave the module in service of drawing a box on it.

    So the page is rasterised here, with filled rectangles over every masked
    range first. What leaves is an image that never contained the contact
    block — the same guarantee `redacted_text` gives, in pixels.

    ── Where the rectangles come from ──────────────────────────────────────────

    Not from re-deriving the contact: from `redacted_text` itself. It is the
    same length as the original character for character, so a run of the mask
    character IS a masked range, and mapping those offsets through the same
    geometry the spans use gives the boxes. That means the image can never
    disagree with the text about what was hidden, which a second derivation
    could.
    """
    resume = _require(session, resume_id)
    document = _source_document(resume)
    if document is None:
        raise HTTPException(
            status_code=404,
            detail=(
                "No original document for this resume — it was pasted as text, or the "
                "stored file has been deleted. The text view carries the same spans."
            ),
        )
    if page < 1 or page > len(document["sizes"]):
        raise HTTPException(status_code=404, detail="No such page in this document.")

    try:
        png = documents.render_page(
            document["data"],
            page - 1,
            zoom=zoom,
            redact=_masked_boxes(resume, document["geometry"], page),
        )
    except Exception as error:  # noqa: BLE001 - a render failure is a degradation
        log.info("M01 page render failed for %s: %s", resume_id, error)
        raise HTTPException(
            status_code=503,
            detail="Could not render that page. The text view still works.",
        ) from error

    return Response(
        content=png,
        media_type="image/png",
        # Content-addressed: the same file and the same zoom is the same image.
        headers={"Cache-Control": "no-store"},
    )


def _source_document(resume: Resume) -> dict | None:
    """The stored upload, parsed for geometry. None when there is not one.

    Re-parsed rather than cached because the parse is deterministic and the
    offsets have to line up with the spans already stored — deriving them a
    second way is how an image and a highlight start disagreeing.
    """
    if not resume.source_sha256 or resume.mime != "application/pdf" or retention.raw_pdf_expired(resume.created_at.date()):
        return None
    suffix = "pdf"
    data = source_bytes(resume.source_sha256, suffix=suffix, uri=resume.source_uri)
    if data is None:
        return None
    try:
        parsed = documents.parse(data, resume.filename)
    except IntakeError:
        return None
    return {"data": data, "geometry": parsed, "sizes": parsed.page_sizes}


#: The character `redact()` masks with. A run of it is a hidden range.
_MASK = "█"


def _masked_boxes(
    resume: Resume, geometry: documents.Document, page: int
) -> list[tuple[float, float, float, float]]:
    """Every rectangle on this page that has to be painted before rendering."""
    boxes: list[tuple[float, float, float, float]] = []
    text = resume.redacted_text
    start = None
    for index, character in enumerate(text + " "):
        if character == _MASK and start is None:
            start = index
        elif character != _MASK and start is not None:
            at, box = geometry.geometry_for(start, index)
            if box is not None and at == page:
                boxes.append(box)
            start = None
    return boxes


# ---------------------------------------------------------------------------
#  Versions (FR-1.15)
# ---------------------------------------------------------------------------


@router.get("/resumes/{resume_id}/diff")
def diff_against(
    resume_id: uuid.UUID,
    against: uuid.UUID = Query(..., description="The older resume to compare with"),
    session: Session = Depends(get_db),
):
    """What changed between two uploads (§7, FR-1.15)."""
    return _diff(session, resume_id, against)


@router.get("/resumes/{resume_id}/diff/{other_id}")
def diff_resumes(
    resume_id: uuid.UUID,
    other_id: uuid.UUID,
    session: Session = Depends(get_db),
):
    """The path form of the above. Both exist for the reason `/ingest` does."""
    return _diff(session, resume_id, other_id)


def _diff(session: Session, newer_id: uuid.UUID, older_id: uuid.UUID) -> dict:
    """`newer_id` is the newer one.

    Compared on claim TEXT rather than id, because every id changes on re-parse
    and an id-keyed diff would report a completely rewritten resume every time
    somebody fixed a typo.
    """
    newer = session.get(Resume, newer_id)
    older = session.get(Resume, older_id)
    if not newer or not older:
        raise HTTPException(status_code=404, detail="Resume not found")
    if newer.candidate_id != older.candidate_id:
        raise HTTPException(
            status_code=422,
            detail="Those resumes belong to different candidates.",
        )

    result = diff_claims(older.claims, newer.claims)
    result["before"] = str(older.id)
    result["after"] = str(newer.id)
    result["identical_content"] = older.content_sha256 == newer.content_sha256
    return result


@router.delete("/resumes/{resume_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_resume(resume_id: uuid.UUID, session: Session = Depends(get_db)):
    """Hard delete, including object storage (§7).

    The contact row goes with it — that is the whole point of a deletion
    request. The correction log does NOT: it is keyed to the content digest
    rather than the row, it holds no document text, and it is the evidence
    behind AC-1.7. A student deleting a resume is asking us to forget the
    resume, not to forget that the parser was wrong nine times.

    The blob is removed only when no other row still cites that digest. Two
    candidates who uploaded the same file share one object, and one of them
    leaving must not break the other's spans.

    **What it does not delete** (2026-10-04): the projects, jobs, skills,
    achievements and certifications this resume held. They are the student's
    record of what they have done, and they live on in the library — read in
    here first if this resume never was. Deleting a resume is "forget this
    document", not "forget that I built this"; the library has its own remove.

    And when the deleted resume was the ACTIVE one, the newest remaining resume
    becomes active, so every module asking for "the student's resume" gets one
    rather than an empty answer while older versions sit there.
    """
    _delete(session, _require(session, resume_id))


def _delete(session: Session, resume: Resume) -> None:
    """The deletion itself, for the student's request and for a resume unused for 12 months."""
    resume_id = resume.id
    digest = resume.content_sha256
    source_digest = resume.source_sha256
    source_suffix = "pdf" if resume.mime == "application/pdf" else "docx"
    candidate_id, was_active = resume.candidate_id, resume.is_active

    if resume.source_uri.startswith("s3://"):
        shared = session.exec(select(Resume.id).where(Resume.source_uri == resume.source_uri, Resume.id != resume.id)).first()
        if shared is None:
            remote = objectstore.from_env()
            if remote is None or not remote.delete(resume.source_uri.removeprefix("s3://")):
                raise HTTPException(503, "The original file could not be deleted. Try again shortly.")

    if resume.parse_status == "ready" or resume.confirmed:
        library.sync(session, resume)
        session.flush()
    marker = session.get(LibrarySynced, resume_id)
    if marker:
        session.delete(marker)
    unused.forget(session, resume_id)

    contact = session.get(ResumeContact, resume_id)
    if contact:
        session.delete(contact)
    for event in session.exec(select(ResumeEvent).where(ResumeEvent.resume_id == resume_id)).all():
        session.delete(event)
    # Its tailored copies go with it: each is this document worded for one job,
    # and printing one needs the original's text (2026-11-17).
    for copy in session.exec(select(TailoredResume).where(TailoredResume.resume_id == resume_id)).all():
        for revision in session.exec(
            select(TailoredRevision).where(TailoredRevision.tailored_id == copy.id)
        ).all():
            session.delete(revision)
        session.delete(copy)
    session.delete(resume)
    session.commit()

    if was_active:
        # Not a failed upload: those rows are kept as a record and are never
        # anybody's resume (a failure must not supersede a working one).
        newest = session.exec(
            select(Resume)
            .where(Resume.candidate_id == candidate_id)
            .where(Resume.parse_status != "failed")
            .order_by(Resume.created_at.desc())  # type: ignore[attr-defined]
        ).first()
        if newest is not None:
            newest.is_active = True
            session.add(newest)
            session.commit()

    others = session.exec(select(Resume).where(Resume.content_sha256 == digest)).first()
    if others is None:
        from .storage import remove

        remove(digest)

    # And the uploaded FILE. Two blobs per resume now — the extracted text and
    # the document it came from — and a delete that removed one of them would
    # leave the student's actual PDF on disk after they asked us to forget it.
    # Same shared-blob check: two students who uploaded identical bytes are one
    # object, and the second one's deletion must not take the first one's file.
    if source_digest:
        still_used = session.exec(
            select(Resume).where(Resume.source_sha256 == source_digest)
        ).first()
        if still_used is None:
            from .storage import remove_bytes

            remove_bytes(source_digest, suffix=source_suffix)
    return None


# ---------------------------------------------------------------------------
#  The library: what the student has had on any resume, kept (2026-10-04)
# ---------------------------------------------------------------------------

LibraryKind = Literal["experience", "project", "achievement", "certification", "education", "skill"]


class LibraryItemOut(BaseModel):
    id: uuid.UUID
    kind: LibraryKind
    text: str
    #: The line it sat under — a project's title, a job's role.
    context: str
    #: Ids of the resumes it was on, deleted ones included: "it was on the
    #: August version" is part of the record.
    sources: list[str]
    #: Added or reworded by the student rather than read off an upload.
    user_written: bool
    first_seen: datetime
    last_seen: datetime


class LibraryOut(BaseModel):
    candidate_id: uuid.UUID
    #: The order a resume reads in, and the order to show them.
    kinds: list[LibraryKind]
    items: list[LibraryItemOut]


class LibraryItemIn(BaseModel):
    kind: LibraryKind
    text: str = Field(min_length=1, max_length=600)
    context: str = Field(default="", max_length=160)


class LibraryItemPatch(BaseModel):
    kind: LibraryKind | None = None
    text: str | None = Field(default=None, min_length=1, max_length=600)
    context: str | None = Field(default=None, max_length=160)


def _item_out(item: LibraryItem) -> LibraryItemOut:
    return LibraryItemOut.model_validate(item, from_attributes=True)


def _own_item(session: Session, candidate_id: uuid.UUID, item_id: uuid.UUID) -> LibraryItem:
    """The item, if it is this student's. Another student's id is a 404, not a
    403: which ids exist is not something a stranger gets to learn."""
    item = session.get(LibraryItem, item_id)
    if item is None or item.candidate_id != candidate_id:
        raise HTTPException(status_code=404, detail="Not in this library")
    return item


@router.get("/resumes/candidate/{candidate_id}/library", response_model=LibraryOut)
def get_library(candidate_id: uuid.UUID, session: Session = Depends(get_db)) -> LibraryOut:
    """Everything the student has had on a resume, by kind.

    Resumes uploaded before the library existed are read into it here, once.
    """
    library.backfill(session, candidate_id)
    session.commit()
    rows = session.exec(select(LibraryItem).where(LibraryItem.candidate_id == candidate_id)).all()
    # By kind; within a kind the latest upload's items first (a student's
    # current work leads, last year's test resume does not), and within one
    # upload the order the resume had them.
    order = {kind: index for index, kind in enumerate(library.KINDS)}
    rows = sorted(
        rows,
        key=lambda r: (order.get(r.kind, len(order)), -r.last_seen.timestamp(), r.first_seen),
    )
    return LibraryOut(
        candidate_id=candidate_id,
        kinds=list(library.KINDS),
        items=[_item_out(r) for r in rows],
    )


@router.post(
    "/resumes/candidate/{candidate_id}/library",
    response_model=LibraryItemOut,
    status_code=status.HTTP_201_CREATED,
)
def add_library_item(
    candidate_id: uuid.UUID, payload: LibraryItemIn, session: Session = Depends(get_db)
) -> LibraryItemOut:
    """The student adds something no resume has said yet — a new certification,
    an award from last week. Adding what is already there returns that item."""
    text = library.clean(payload.text)
    if not text:
        raise HTTPException(status_code=422, detail="Nothing left to add once cleaned")
    draft = library.Draft(payload.kind, text, library.clean(payload.context), user_written=True)
    added = library.add_drafts(session, candidate_id, [draft], source=None)
    item = (
        added[0]
        if added
        else library.find(session, candidate_id, payload.kind, library.normalise(text))
    )
    session.commit()
    assert item is not None
    session.refresh(item)
    return _item_out(item)


@router.patch("/resumes/candidate/{candidate_id}/library/{item_id}", response_model=LibraryItemOut)
def edit_library_item(
    candidate_id: uuid.UUID,
    item_id: uuid.UUID,
    payload: LibraryItemPatch,
    session: Session = Depends(get_db),
) -> LibraryItemOut:
    """Reword an item, retitle it, or move it to another kind. Rewording it into
    one the library already holds merges the two."""
    item = _own_item(session, candidate_id, item_id)
    if payload.text is not None and not library.clean(payload.text):
        raise HTTPException(status_code=422, detail="Nothing left once cleaned")
    library.edit(session, item, text=payload.text, context=payload.context, kind=payload.kind)
    session.commit()
    session.refresh(item)
    return _item_out(item)


@router.delete(
    "/resumes/candidate/{candidate_id}/library/{item_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_library_item(
    candidate_id: uuid.UUID, item_id: uuid.UUID, session: Session = Depends(get_db)
) -> None:
    """Remove one item. It comes back only if a NEW upload contains it."""
    session.delete(_own_item(session, candidate_id, item_id))
    session.commit()


@router.delete("/resumes/candidate/{candidate_id}", tags=["rights"])
def erase_candidate(
    candidate_id: uuid.UUID,
    principal: Principal | None = Depends(enforce_access),
    session: Session = Depends(get_db),
) -> dict:
    """Settings' "Delete everything", M01's part (2026-12-10): every resume, uploaded file,
    contact, tailored copy, library item and correction held on this student. A file another
    student also uploaded stays for them. The student or an admin only."""
    require_candidate(principal, candidate_id)
    removed = erase_candidate_rows(session, candidate_id)
    return {"module": "M01", "candidate_id": str(candidate_id), "deleted": removed}


@router.delete("/resumes/candidate/{candidate_id}/library", status_code=status.HTTP_204_NO_CONTENT)
def clear_library(candidate_id: uuid.UUID, session: Session = Depends(get_db)) -> None:
    """Remove every item — the library's own right to erasure, since deleting a
    resume deliberately leaves it alone. The resumes still on file are not read
    back in; the next upload starts it again."""
    for item in session.exec(
        select(LibraryItem).where(LibraryItem.candidate_id == candidate_id)
    ).all():
        session.delete(item)
    # Resumes uploaded before the library existed would otherwise be read in on
    # the next visit, refilling what the student just cleared.
    for resume in session.exec(select(Resume).where(Resume.candidate_id == candidate_id)).all():
        if session.get(LibrarySynced, resume.id) is None:
            session.add(LibrarySynced(resume_id=resume.id, candidate_id=candidate_id))
    session.commit()


class ReminderOut(BaseModel):
    """A reminder to send today. No email here: M01 has none. The shell's server knows it."""

    resume_id: uuid.UUID
    candidate_id: uuid.UUID
    filename: str | None
    delete_on: date
    days_left: int


class SweepOut(BaseModel):
    deleted: int
    #: Due for deletion, but a stored file could not be removed. Tried again next time.
    failed: int
    reminders: list[ReminderOut]


@router.post(
    "/resumes/unused/sweep",
    response_model=SweepOut,
    tags=["rights"],
    dependencies=[Depends(require_role(Role.admin))],
)
def sweep_unused(session: Session = Depends(get_db)):
    """Delete resumes unused for 12 months whose reminders have gone out, and say which reminders
    are due today (`unused.py`). The shell's server asks this through the day; asking again
    changes nothing until a reminder is confirmed."""
    deleted, failed, reminders = unused.sweep(session, lambda resume: _delete(session, resume))
    return SweepOut(
        deleted=deleted, failed=failed, reminders=[ReminderOut(**vars(r)) for r in reminders]
    )


@router.post(
    "/resumes/unused/{resume_id}/reminded",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["rights"],
    dependencies=[Depends(require_role(Role.admin))],
)
def confirm_reminder(resume_id: uuid.UUID, session: Session = Depends(get_db)) -> None:
    """Today's reminder was sent. Only this moves a resume towards deletion."""
    unused.reminded(session, _require(session, resume_id))


class ShareIn(BaseModel):
    """A student granting somebody sight of their claims (§15 decision 4)."""

    grantee: str
    days: int | None = 90


@router.post("/resumes/{resume_id}/share", status_code=status.HTTP_201_CREATED)
def share_resume(resume_id: uuid.UUID, payload: ShareIn, session: Session = Depends(get_db)):
    """The student decides who sees this (§15 decision 4).

    The decision itself is not made here — the placement cell has not been
    asked yet. What is decided is the SHAPE: a grant is to somebody named, it
    expires, and revoking leaves a trace. Whichever way the policy lands, it
    lands as configuration on top of this rather than as a rewrite.
    """
    resume = _require(session, resume_id)
    grant = ShareGrant(
        resume_id=resume.id,
        candidate_id=resume.candidate_id,
        grantee=payload.grantee,
        expires_at=(datetime.now(UTC) + timedelta(days=payload.days) if payload.days else None),
    )
    session.add(grant)
    session.commit()
    session.refresh(grant)
    return grant


@router.delete("/resumes/{resume_id}/share/{grantee}", status_code=status.HTTP_200_OK)
def revoke_share(resume_id: uuid.UUID, grantee: str, session: Session = Depends(get_db)):
    """Withdraw a grant. Recorded, not deleted.

    A student who shared and then withdrew has a right to know it was
    withdrawn, and a row removed from the table cannot tell them that.
    """
    grants = session.exec(
        select(ShareGrant)
        .where(ShareGrant.resume_id == resume_id)
        .where(ShareGrant.grantee == grantee)
    ).all()
    revoked = 0
    for grant in grants:
        if grant.revoked_at is None:
            grant.revoked_at = datetime.now(UTC)
            session.add(grant)
            revoked += 1
    session.commit()
    return {"revoked": revoked, "grantee": grantee}


@router.get("/resumes/{resume_id}/disclosure", tags=["meta"])
def disclosure(
    resume_id: uuid.UUID,
    viewer: str = Query(..., description="Who is asking"),
    session: Session = Depends(get_db),
):
    """What this viewer may see, and until when (§15 decisions 3 and 4).

    Fails closed: a viewer with no grant gets `aggregate_only`, which is §15's
    proposed default and the only sensible one to hold while the decision is
    open. There is no auth in this platform yet, so this ANSWERS the question
    rather than enforcing it — the answer is the part that has to exist before
    anything can enforce anything.
    """
    resume = _require(session, resume_id)
    grants = session.exec(select(ShareGrant).where(ShareGrant.resume_id == resume_id)).all()
    level = retention.disclosure_for(list(grants), viewer=viewer, candidate_id=resume.candidate_id)
    created = resume.created_at.date()
    policy = retention.retention_policy()
    use = session.get(unused.ResumeUse, resume.id)
    kept_until = unused.scheduled_deletion(use) if use else retention.expires_on(created)
    return {
        "resume_id": str(resume.id),
        "viewer": viewer,
        "disclosure": level.value,
        "may_see_individual_claims": level is not Disclosure.aggregate_only,
        "retention": {
            **policy,
            "created_on": created.isoformat(),
            "expires_on": kept_until.isoformat(),
            "expired": retention.raw_pdf_expired(created),
        },
    }


@router.get("/quality", tags=["meta"])
def quality_report(session: Session = Depends(get_db)):
    """AC-1.7, answerable (§13).

    *"Confirmation screen edit rate; tracked; > 40% means the parser needs
    work."*  Every correction was already on disk and nothing added them up, so
    the criterion was a column rather than a number anybody could look at.

    Rates are over CONFIRMED resumes only. A student who has not reached the
    confirmation screen has not declined to correct anything, and counting them
    as agreement is how an edit rate flatters itself.
    """
    resumes = session.exec(select(Resume).where(Resume.parse_status != "failed")).all()
    confirmed = [r for r in resumes if r.confirmed]
    corrections = session.exec(select(ResumeCorrection)).all()

    corrected_ids = {c.resume_id for c in corrections}
    edited = [r for r in confirmed if r.id in corrected_ids]
    rate = len(edited) / len(confirmed) if confirmed else 0.0

    by_target: dict[str, int] = {}
    for correction in corrections:
        key = f"{correction.target}.{correction.field}"
        by_target[key] = by_target.get(key, 0) + 1

    failed = session.exec(select(Resume).where(Resume.parse_status == "failed")).all()
    failures: dict[str, int] = {}
    for row in failed:
        code = (row.parse_error or "unknown").split(":", 1)[0]
        failures[code] = failures.get(code, 0) + 1

    return {
        "resumes": len(resumes),
        "confirmed": len(confirmed),
        "edit_rate": round(rate, 3),
        # §13's own threshold, evaluated rather than left to the reader.
        "edit_rate_target": 0.40,
        "parser_needs_work": rate > 0.40,
        "corrections": len(corrections),
        "corrections_by_target": dict(sorted(by_target.items())),
        "needs_review": sum(1 for r in resumes if r.parse_status == "needs_review"),
        "ocr_used": sum(1 for r in resumes if r.ocr_used),
        "two_column": sum(1 for r in resumes if r.columns > 1),
        # Which uploads are failing, and how — the question the dead
        # `parse_error` column could not answer.
        # FR-1.17: an operator who has not set the key should be able to
        # find that out without reading the logs.
        "pii_encrypted_at_rest": crypto.key_configured(),
        # §6.1 asks for a virus scan before parsing. There is not one, and
        # a stubbed "scanned: true" would be worse than the honest gap.
        "virus_scan": not objectstore.scan_required(),
        "object_store": "s3" if objectstore.configured() else "local",
        "retention": retention.retention_policy(),
        "failed": len(failed),
        "failures_by_code": dict(sorted(failures.items())),
        # AC-1.6, evaluated rather than left in a column. `parse_ms` has been
        # written since the first commit and nothing ever added it up, so the
        # criterion was a number on every row and an answer on none — the same
        # shape AC-1.7 was in. §11 budgets p95 at 22 s and §13 gates it at 25.
        "timing": _timing(resumes),
    }


#: AC-1.6's target, in milliseconds. §13: "p95 end-to-end parse (2 pages, no
#: OCR) ≤ 25 s". The OCR exclusion is the whole reason this is measured
#: separately below: §11 budgets OCR alone at 15 s p95, so a corpus with
#: scanned resumes in it would breach a target that was never about them.
PARSE_P95_TARGET_MS = 25_000


def _percentile(values: list[int], fraction: float) -> int:
    """Nearest-rank percentile.

    Not interpolated. On the handful of resumes a dev machine holds, an
    interpolated p95 reports a duration no parse actually took — and the
    question here is "did a real parse breach the budget", which wants a real
    measurement.
    """
    if not values:
        return 0
    ordered = sorted(values)
    rank = max(1, math.ceil(fraction * len(ordered)))
    return ordered[min(rank, len(ordered)) - 1]


def _timing(resumes: list[Resume]) -> dict[str, Any]:
    """How long parsing actually takes, against §13's line.

    Measured over the resumes AC-1.6 is about: parsed, and not read from an
    image. Both exclusions are the criterion's own words, not a flattering
    filter — and both counts are reported so nobody has to guess how much of
    the corpus was set aside.
    """
    eligible = [r for r in resumes if r.parse_ms > 0 and not r.ocr_used]
    durations = [r.parse_ms for r in eligible]
    ocr = [r.parse_ms for r in resumes if r.parse_ms > 0 and r.ocr_used]

    p95 = _percentile(durations, 0.95)
    return {
        "measured": len(durations),
        "excluded_ocr": len(ocr),
        "p50_ms": _percentile(durations, 0.50),
        "p95_ms": p95,
        "max_ms": max(durations) if durations else 0,
        "target_ms": PARSE_P95_TARGET_MS,
        # False on an empty corpus: nothing has breached a budget it has not
        # been asked to meet, and reporting "over" for zero parses would make
        # a fresh clone look broken.
        "over_budget": bool(durations) and p95 > PARSE_P95_TARGET_MS,
        # Reported alongside rather than folded in — §11 budgets OCR at 15 s of
        # its own, so a slow scanned resume is expected rather than a breach.
        "ocr_p95_ms": _percentile(ocr, 0.95),
    }


@router.get("/resumes/{resume_id}/events", response_model=list[ResumeEvent], tags=["meta"])
def list_events(resume_id: uuid.UUID, session: Session = Depends(get_db)):
    """The `resume.*` stage boundaries recorded for this resume (FR-1.20).

    Readable over HTTP because an event stream nobody can look at is one that
    quietly stops being emitted.
    """
    return session.exec(select(ResumeEvent).where(ResumeEvent.resume_id == resume_id)).all()
