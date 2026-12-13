# M01 — TODO


> **Completion: 92%** — 17 of 20 functional requirements met, 3 partially. From this module's own audited FR table. Functional requirements are not the whole spec: the acceptance gates, edge cases and screens are tracked separately below, and the remaining work is not spread evenly across them.
>
> _Method: `(met + ½ × partial) ÷ total`, from the FR table below, 2026-08-28. One measure applied the same way to all nineteen modules so they compare; it counts requirements, not screens or gates._

Task list for taking **M01 Resume Ingestion & Claim Extraction** to 100% of
[M01_Resume_Ingestion.md](M01_Resume_Ingestion.md).

> **Read this first when starting a session on M01.** It is the running state of
> the module: what is done, what is next, and what is deliberately deferred.
> Update it as things land — a stale list is worse than no list, because the
> next session trusts it.

- **Repo:** `resume-ingestion` · **Ports:** API `8101`, web `5201`
- **Run the suite:** `Backend/.venv/Scripts/python -m pytest`
- **Run the gates only:** `Backend/.venv/Scripts/python -m pytest -m gate`
- **Lint:** `Backend/.venv/Scripts/python -m ruff check Backend/`

Legend: ✅ done · 🟡 partly done · ⬜ not started

### 2026-11-17 — tailored copies, a generated PDF, and the student's photo

- ✅ **Tailored copies** (`tailor.py`, `tailored_api.py`,
  `/v1/resumes/{id}/tailored/...`): a resume as blocks, worded for one target
  (M02's job), every change a revision, any revision restorable, the uploaded
  resume never written, copies deleted with their resume. Contact lines are
  locked: masked on screen, printed only in the owner's download.
- ✅ **The PDF is generated**, keeping the original's page size, margins, body
  size and serif or sans; preview images and the download are the same file,
  and `/layout` gives every printed line's rectangle for the claim trace.
- ✅ **The photo**: the student's picture from Settings (M04), else the photo
  printed on the uploaded resume; top right, text flowing beside it; on or off
  per copy (`PATCH .../style`).
- ✅ **A line worded for one requirement** (`rewrite.reword_for_requirement`):
  a draft that adds or drops a number, or names a new tool, is discarded with
  the reason.
- ✅ **Shared UI** for M02: `ResumeList`, `FixDiff`, `TailoredEditor`,
  `TailoredPreview`, `TailoredRewrite`, `DownloadPdf`, `PhotoToggle`; and a
  Versions list on the review page with `/resumes/:id/versions/:copy`.
- Tests: **380 passed**, **27** gates (`test_tailored.py`).

---

### 2026-10-22 — a drill M06 refuses says why (`f8ad4e8`)

- ✅ **"In progress", not "did not accept"**: when M06 answers a drill with
  409 because the student already has an interview running, the hand-off
  says "You have an interview in progress. Finish or end it, then start the
  drill", and links to it (`session_url`). Until now every refusal read "the
  interview engine is running but did not accept the drill", and a student who
  had left a drill open could not tell why the next one would not start. Any
  other failure keeps that message (`_drill_refused`). M06 now also lets a
  new session replace a live drill, and ends a drill the student leaves
  (M06's realism overhaul, `Mock_Interview_Engine/plan_in_depth/M06_OVERHAUL.md`).
- Tests: the 409 case in `test_api.py` — 353 passed, lint clean.

### 2026-10-13 — a returning student's page opens on their resumes

- ✅ **A student with resumes on file gets "Your resumes"** (`cabe6a4`): the
  list first, the dropzone below it as "Upload a new version", and no "Skip
  for now", since there is nothing to skip. A student with five resumes was
  greeted as a first-timer ("Let's start with your resume") above the list
  they came back for (2026-10-13 UI sweep). A first-timer's page is
  unchanged; FR-1.14's escape hatch is still there whenever there is no
  resume.
- No requirement moves. Counted 2026-10-17 by running the suite: **352
  passed**, **27** gates.

### 2026-10-04 — Review & fix, and the library

- ✅ **Review & fix** (`/resumes/:id/review`, `review.py`): eleven deterministic
  checks in four groups; each failing line is a card — Apply fix, Fill the
  blanks, Edit, Ignore, Practise defending it — beside the document showing
  every applied edit. Counts, never a total (§15 decision 1). A fix removes
  words or leaves a [blank]; it never adds a fact (§15 decision 2). Asked for
  as the free answer to Resume Worded.
- ✅ **Run on a real PDF, four checks said untrue things**, now fixed: counts
  read as "no number"; 22 skills called unused (a skill is used when any
  project or job line names it, and a list's label is not part of the name);
  three blanks on a 53-word bullet; a before-and-after template on a patent.
- ✅ **The library** (`library.py`, `/v1/resumes/candidate/{id}/library`,
  `/resume/library`): every upload adds its project and job lines with their
  titles, achievements, certifications, education and skills, de-duplicated
  per student and read once per resume. Deleting a resume keeps them — the
  record of progress — and asks first, in a dialog that says what goes and
  what stays. "Build a new resume" turns a selection into resume text; the
  review editor has "Pick from your library".
- ✅ Deleting the current resume makes the newest remaining one current, never
  a failed upload. Uploading an older version again makes it current (EC-1.9).
  Re-uploading a file read before originals were kept attaches the original,
  so its page view comes back.
- ✅ One front door at `/resume`, standalone and in the shell; every page is
  reachable in the shell; plain words. The hidden file input has a label (axe).
- No requirement moves: the review and the library are beyond §4. 92% stands.

### 2026-10-03 — `seed.py` is safe to run again

- ✅ It gave every row a random id, so each run added the same two resumes again.
  Ids are now derived from what is seeded, a row already there — by id or by
  content, for a database the old script seeded — is left alone, and tables are
  created first so it works before the module has ever started.
  `Platform_Shell/start.bat seed` runs it with every other module's.
- ✅ The model-key loader in `llm.py` reads the `keys.txt` beside the repos
  (and `AI_KEYS_FILE`), as M02's always has.

### 2026-10-03 — one session for the page (Platform_Core v0.12.0)

- ✅ **`components/candidate.ts` is `@ai/core`'s session in this module's words.** It kept its
  own id under its own localStorage key and set the page's identity headers
  itself, as three other modules did, so in Platform_Shell the student was
  whoever's module loaded last. The shell's sign-in screen sets the session
  now; standalone signs in as the seeded student only when nobody is. The old
  key is migrated, so no browser loses its student.
- ✅ Pinned to v0.12.0 on both halves; the lockfile resolves `9ee259c`.

### 2026-10-02 — Platform_Core v0.11.0, and the shared guard

- ✅ Both halves move to Platform_Core **v0.11.0**: the backend from v0.9.0
  (the lock file pins v0.11.0's commit), and the frontend from v0.9.1.
- ✅ The router guard is Platform_Core's **`candidate_guard`**, replacing this
  module's hand-written copy; M02 and M06 replaced theirs the same day. What
  stays here is the resume-to-student lookup, read through `get_db` so the
  test override still applies. Since v0.11.0 the guard also reads a student
  named in the query.
- ✅ `test_access.py` adds the shared stranger check from the OpenAPI
  document, beside the hand-written checks with a real resume behind the id.

## 0. Ideas and scouting

Things worth building that did not come from the spec — usually from reading
somebody else's implementation. **New ideas go at the top of this section.**

The rule we keep arriving at: borrow a **technique**, not a **component**. The
platform's contracts — character offsets, per-fact provenance, permanent
evidence — are more demanding than general-purpose tools assume, so integration
usually costs more than reimplementing the one idea we actually wanted.

### ⬜ Resume ↔ JD coverage at upload — the cold-start screen M02 cannot show

Ask for a JD alongside the resume, then say which requirements the resume
actually speaks to. Optional, always: M02 §2.3 door 3 ("just pick a role") is
mandatory and requiring a JD here would break it from the other end.

**Why it belongs to M01 and not to M02.** M02 Screen 2 already draws
requirement-by-requirement coverage — but every bar on it is driven by θ from
M04. On day one a new student has no θ, so **every row reads "not measured"**,
and the screen is emptiest for exactly the user forming their first impression.
Resume↔JD coverage needs no interview history at all. Both sides are already
normalised through M04's alias table, so it is a join over data both modules
hold on the day the student arrives.

```
for each JD requirement r:
    claims = M01 claims whose subject_concepts ∩ r.concept_ids ≠ ∅
    state  = "unclaimed"  if not claims          # the JD asks; the resume is silent
             "risky"      if max(band) == risky  # claimed, and hard to defend
             "vague"      if max(band) == vague
             "supported"  if any band == strong
    evidence = the claim's own span → highlights in the document pane
```

Three states, three different actions, and **none of them is "add keywords"**:

- **unclaimed** — *the JD asks for DBMS and your resume never mentions a
  database. If you have used one, say so.* The only honest resume advice in the
  product, and the exact opposite of keyword stuffing.
- **risky** — you claimed it and the claim is the kind a panel attacks →
  the defend drill, which is AC-1.8's numerator.
- **supported** — specific, checkable, yours.

**The line that keeps it inside the module's own rules:**

> Your resume covers 6 of 8 requirements. Covering is not defending — 4 of those
> 6 are claims we would expect a panel to attack. Here is the 20-minute mock
> that finds out which.

**The trap, stated so it is not walked into.** A resume bullet is a *claim*;
mastery is *evidence*. This screen measures claim coverage and must be labelled
as such. The moment it says "you are 75% ready for this role" it has asserted an
ability estimate from a document the student wrote about themselves, which is
the one inference M01 exists to refuse. It reads as claim coverage until θ
exists, and then M02's view supersedes it.

**Needs:** M02's `RequirementSet` (already a contract), and a `POST` that takes
a JD alongside the resume or attaches one after. No new parsing, no new model
call, no new score.

### Scouting verdict: pdf-inspector — **do not adopt, take two ideas**

From reading [firecrawl/pdf-inspector](https://github.com/firecrawl/pdf-inspector)
(Rust, MIT). Its extraction engine is **not** worth adopting — M01 already does
columns, typography, tables and OCR routing, its headline output is Markdown
where our whole contract is character offsets, and a native binding is a demo
that does not start on a marker's laptop. Two of its ideas are worth taking.

### ⬜ Encoding-corruption detection — a real gap, confirmed

```
138 chars, clears the 100-char OCR threshold
language: unknown
notes: NONE — accepted silently
```

That is private-use-area mojibake, the classic broken-`ToUnicode` signature.
M01 accepts it, produces a confidently empty parse, and tells the student
nothing. The garbled-Latin variant is worse in a different way — it gets
flagged, but as **German**, which is a wrong explanation rather than no
explanation.

This is exactly the silent-wrong-answer class the module is written against,
and we do not catch it. A PDF whose font map is broken extracts something that
has the LENGTH of text and none of the meaning, so every check downstream —
the OCR threshold, the language guess, the section lexicon — is being asked
about characters that are not letters.

Detect on: private-use-area codepoints, no vowels, absent word structure, a
character distribution nothing like prose. Route it to OCR, which is the one
thing that can actually read such a page, and say so.

### ⬜ Per-page OCR routing

`parse_pdf` OCRs the WHOLE document when the text layer is thin. A resume with
one scanned page gets everything OCR'd — slower, and
`OCR_CONFIDENCE_PENALTY` lands on pages that did not need it, so a perfectly
readable page 1 is reported as less certain than it is.

Route per page instead: classify each page's text layer, OCR only the ones that
need it, and apply the penalty only to those. Roughly twenty lines in
`parse_pdf`.

---

## 1. Where the module stands

| | |
|---|---|
| Backend tests passing | **305** (offline, no API key, no socket) |
| Release gates (§13) | **27 gate tests pass** — AC-1.1 (paste + upload), AC-1.2, AC-1.6, AC-1.9, the two contract gates, and AC-1.3/1.4/1.5 as regression floors |
| FRs met | **19 fully · 1 partially · 0 missing** |
| §7 API surface | **34 routes · every one reachable from a screen**, enforced at `-m gate` |
| Completion | **~90%** of the written spec, and the last 10% is not evenly spread — see §11 |

*Audited 2026-08-25 against the spec section by section, verifying in code
rather than from this file. `pytest` 305 passed · `pytest -m gate` 27 passed ·
`ruff check` clean · `tsc --noEmit` clean · `npm run build` clean ·
`research/score_golden.py` 1.000 / 1.000 / 1.000.*

> **The completion figure moved down, not up.** The 2026-08-23 pass counted
> functional requirements and got ~98%, which was true and misleading: FRs are
> not the whole spec. §11 audits what the FR table does not cover — the KPI in
> §13, the semantic tier in §6, the screens in §2.3 and §8 — and those are where
> the remaining work is. Nothing regressed; the measurement got honest.

---

## 2. Functional requirements (§4)

| ID | Requirement | State | Where |
|---|---|---|---|
| FR-1.1 | Accept PDF, DOCX, pasted text; named error otherwise | ✅ | `documents.py` |
| FR-1.2 | Immutable raw storage keyed by SHA-256 | 🟡 | Remote originals use create-only binary writes and digest-checked reads. An approved period gates reads and enables the expiry job. Verify against the deployed bucket and obtain the retention decision. |
| FR-1.3 | Text layer with per-word bboxes and page numbers | ✅ | `documents.py` |
| FR-1.4 | Multi-column detection + correct reading order | ✅ | `documents.detect_columns` |
| FR-1.5 | Section segmentation with per-section confidence | ✅ | lexicon + typography (font size, bold) + caps + word count |
| FR-1.6 | Entities: name, education, dates, institutions, roles | ✅ | `entities.py` |
| FR-1.7 | Every skill mention → `concept_id` or `unmapped` | 🟡 | Embedding fallback is implemented after exact and fuzzy matching. It requires a configured provider and M04 confirmation. Verify on the deployed provider. |
| FR-1.8 | Each bullet a `ResumeClaim` with a verbatim span | ✅ | `claims.extract_claims` |
| FR-1.9 | Score specificity / verifiability / ownership / recency | ✅ | Specificity includes scope, method detail and deterministic cosine similarity to generic wording. Ownership distinguishes stated roles and recency decays by month. Existing risk bands and ordering remain. |
| FR-1.10 | 1–3 escalating probe questions per claim | ✅ | `claims.probes_for` |
| FR-1.11 | Confirmation UI: edit sections, bullets, skills, dates | ✅ | all four editable; claims deletable (EC-1.17) |
| FR-1.12 | Corrections persisted and treated as ground truth | ✅ | `revisions.py` |
| FR-1.13 | Red flags, all six kinds | ✅ | `claims.find_red_flags` |
| FR-1.14 | Product fully usable with no resume at all | ✅ | Skip → `/skipped`, gate-tested |
| FR-1.15 | Re-upload with a diff view | ✅ | `DiffPage.tsx` at `/resumes/:id/diff` |
| FR-1.16 | OCR fallback when the text layer is empty | ✅ | PaddleOCR installed and verified reading a real scan |
| FR-1.17 | Contact block never rendered, logged, or modelled | ✅ | separation, redaction, and an encrypted column (`crypto.py`) |
| FR-1.18 | p95 ≤ 25 s for a 2-page resume | ✅ | `parse_ms` on every row, and `GET /v1/quality` now computes the p95 against the 25 s line. Recording it was never the same as meeting it |
| FR-1.19 | Auto-STAR rewrite for weak claims, on request only | ✅ | `rewrite.py` |
| FR-1.20 | `resume.*` analytics events at every stage boundary | ✅ | `events.py` |

---

## 3. Done — backend

- ✅ `config.py` — every threshold in one file, as §6.6 demands
- ✅ `documents.py` — magic-byte intake, PDF words + bboxes, column detection,
      reading order, DOCX tables as `key: value`, page cap, OCR seam
- ✅ `safety.py` — prompt-injection filter, homoglyph folding, `security_events`
- ✅ `skills.py` — `SkillMention` with context, mapping method, confidence,
      occurrence count, and the weekly unmapped queue
- ✅ `rewrite.py` — deterministic STAR skeleton, suggestion only
- ✅ `claims.py` — six red-flag kinds, paragraph fallback, spec prominence,
      bboxes on spans, `verify_spans` enforcing AC-1.1
- ✅ `dates.py` — one definition of a date range, shared by `claims.py` and
      `entities.py`; two-digit years, open-ended ranges
- ✅ `headings.py` — the §6.3 lexicon, 163 variants, shared by the segmenter
      and the extractor. It was 49 in two drifting copies
- ✅ `golden.py` + `research/` — the golden-set harness and corpus
- ✅ `models.py` — parse lifecycle: `mime`, `page_count`, `parse_status`,
      `parser_version`, `ocr_used`, `columns`, `is_active`, `confirmed`
- ✅ `router.py` — the whole §7 API surface, bar the items deferred in §8
- ✅ Eight test files: `test_api`, `test_claims`, `test_documents`,
      `test_golden`, `test_pipeline`, `test_revisions`, `test_safety`,
      `test_skills`

Landed after the golden set and the live runs started finding things (§4b):

- ✅ One heading lexicon instead of two, 49 variants → 163, with a test
      asserting every skills heading is also an enumerating one
- ✅ `Position of Responsibility` / `Leadership` reclassified as `experience`,
      so they produce claims; hobbies and activities stay in `extras`
- ✅ Probes branch on claim type — leadership, achievement, research,
      learning, engineering — with a quoted number still outranking the family
- ✅ Inline headings (`Skills: Python, SQL`), gated on an exact lexicon hit
- ✅ `.NET` keeps its leading dot

## 4. Done — frontend

Rebuilt against the current `ResumeOut`. Typecheck and production build both
clean; verified against a live API on :8101 through the Vite proxy.

- ✅ `types.ts` / `api.ts` — the whole surface, including SSE and multipart
- ✅ `ResumeDropzone` — file + paste + first-class Skip, capability-gated
- ✅ `ParseProgress` — narrated stages, ARIA live region, slow-parse copy
- ✅ `ConfirmationEditor` — sections, bullets and skills, all editable
- ✅ `ClaimMap` + `ClaimCard` — bands, probes, "the one thing to fix first"
- ✅ `RedFlagBanner` — severity-ordered, every flag carries its answer
- ✅ `SkillChipEditor` — add/remove, hatched unmapped group preserved
- ✅ `RewriteDiff` — blanks rendered as blanks, no apply button by design
- ✅ `SourceHighlight` — click a claim, highlight its span in the document
- ✅ a11y — `j`/`k`/`Enter`/`e`, focus rings, never colour alone

Two fixes worth remembering:

- `/status` was never in the Vite proxy, so the dev server answered with
  index.html and a 200. The Dependencies page failed on JSON parsing, which
  reads as "the registry is broken" rather than "this path is not proxied".
- `types.ts` declared `raw_text`, which stopped being sent when PII isolation
  landed. The read-back screen rendered `undefined` — a blank panel, no error,
  on the one screen whose job is showing the student we read their document.

## 4b. Found by running it, not by reading it

The golden set and the live end-to-end runs each surfaced defects that no
amount of unit testing had. Listed because the pattern is the useful part: all
five were invisible from inside the module.

- **Two heading lexicons had drifted**, and the failure mode is asymmetric — in
  the section table only, the section is labelled right and every skill under it
  is invisible. One table in `headings.py` now, 49 variants → 163.
- **`Position of Responsibility` was filed under `extras`**, which is not a
  claim-bearing section. A student who led a 200-person festival got no claim,
  no probe and no score for it.
- **Probes were grounded in the bullet's nouns but not its verb**, so a
  coordination role was asked "how did you implement this project?".
- **`Skills: Python, SQL` on one line was not a heading**, so one-page resumes
  had no sections at all.
- **`.NET` lost its leading dot.** The golden metric could not see it —
  `normalise_alias` folds the dot away — but the student would have.

## 4c. The frontend caught up with the backend (2026-08-25)

Ten of thirty-one routes had **no client at all**, and four hooks that existed
were mounted by no screen. Neither half could see it: the backend suite passed,
the frontend built, and the feature did not exist.

- ✅ **Every route has a client; every hook has a screen.**
      `tests/test_contract.py` reads both halves and fails `-m gate` on either.
      It carries an explicit two-entry allowlist for the server's own aliases
      (`/resumes/ingest`, `/diff/{other}`), and a third test stops that
      allowlist becoming a parking space.
- ✅ **Three new screens** — `…/audit` (correction log + event stream),
      `…/privacy` (contact release, share grants, disclosure, retention,
      deletion), `/quality` (AC-1.7 against §13's line).
- ✅ **Dates are editable** (FR-1.11). §2.3 asks for "sections, bullets, skills,
      and dates"; three of the four had been editable since the confirmation
      pass was built. A mis-read date drives the gap flag the student is then
      told to prepare an answer for.
- ✅ **A claim can be struck** (EC-1.17). The QA script had assumed this button
      for months. The endpoint was there; the button was not.
- ✅ **`claim_type` is correctable.** The last correctable field with no control,
      and the one that decides which probe family a bullet gets.
- ✅ **Red flags and skills read from their own endpoints.** Both screens were
      re-deriving from the raw resume, so the server's severity ordering was
      discarded and the most serious flag could render third.

### Three defects found by looking at the rendered page

The pattern from §4b again — none of these was visible from inside a test.

- **`Multi-modal Learning` came out as three skills.** The PDF wrapped it at its
  own hyphen and the line break split it into `NLP`, `Multi-` and
  `modal Learning`. `extract.py` now rejoins a hyphen-wrapped word, keeping the
  hyphen; `skills.py` searches break-tolerantly so the repaired label still
  resolves its span in the unrepaired document.
- **Every risky claim got identical probes.** The subject fell back to the
  constant `"this project"` whenever nothing resolved, so six risky bullets
  produced eighteen near-identical lines. `claims.subject_of` now reads it off
  the sentence. The ladder was never the problem; the noun was.
- **Two skill sections that read as one.** "Mapped to nothing" and "never used
  in a bullet" are genuinely different questions that overlap almost completely
  on a real resume. They are two independent properties of one skill, so they
  are now two tags on one row.

## 5. Tests (§12, §13)

- ✅ **AC-1.2 [GATE]** — the product is usable end to end with no resume
- ✅ AC-1.1 extended to the file-upload path
- ✅ Date parser across the real Indian formats — 9 cases including the
      two-digit forms `Jan'24` and `2022-26`, plus the guard that keeps
      `problems 12 - 15` from becoming a career timeline
- ✅ Bullet segmentation — 9 glyph styles, wrapped bullets, paragraph fallback
- ✅ Risk-scoring monotonicity: adding a quantifier never increases risk
- ✅ Golden set harness — 20 annotated resumes across five sets, scored in CI
      as a regression floor. Section F1 1.000, skill precision 1.000, skill
      recall 1.000
- ✅ Adversarial suite — injection in visible text, homoglyphs, 10 MB of
      repeated text, and the `05_traps.json` set written to make the parser
      wrong
- ✅ Intake edge cases — `.doc`, encrypted PDF, zero-byte, oversize, 8-page CV

The one open test item is a **data** task and is tracked in §7: replacing the
synthetic corpus with real consented resumes. Until then AC-1.3, AC-1.4 and
AC-1.5 are enforced as regression floors and are **not** measured.

## 6. Done — docs

- ✅ `README.md` — rewritten against what is actually built
- ✅ `dependencies.txt` — the new packages and what their absence removes
- ✅ `pyproject.toml` — pymupdf, python-docx, python-multipart; `[ocr]` extra

## 7. Next

One thing is left that is not waiting on another module, and it is a **data**
task rather than a code one:

- ⬜ **Real resumes for the golden set.** The harness, the corpus schema, the
      scorer and the CI gates are all built and green
      ([research/README.md](../research/README.md)). What is synthetic is the
      *documents*: they were written to cover the shapes the spec names, by the
      same hand that wrote the parser, so the numbers are an optimistic
      estimate. That makes them a real regression gate and **not** the AC-1.3 /
      AC-1.4 / AC-1.5 acceptance measurement, which stays unmeasured.

      To close it: collect ~30 resumes with consent from seniors, annotate them
      in the same schema, drop them in `research/data/golden/resumes/`, and flip
      `golden.MEASURES_REAL_WORLD` to `True`. No code changes.

Everything else is waiting on another module — see §8.

---

## 8. Deferred — inter-module

Not gaps in M01. Each needs a module that is not built or not wired yet, and
each is listed here so it is not mistaken for an oversight.

| Item | Waiting on |
|---|---|
| `POST /v1/resumes/{id}/claims/{cid}/drill` | M06 Mock Interview Engine |
| `linked_repo_id` on a claim; `verifiability = 1.0` for a verified repo | M03 GitHub Analyzer |
| Live concept ontology beyond the five-entry fallback | M04 reachable on :8104 |
| Probe `expects` handed over as rubric key-points | M13 Evaluation Engine |
| Claim provenance into the evidence ledger | M19 Reports & Dashboards |
| `mapping_method="embedding"` (§6.4 step 4) | a platform embedding service |
| `mapping_method="alias_fuzzy"` (§6.4 step 3) | `rapidfuzz` + the 2,000-entry alias table |
| Async parse worker + `202 Accepted` | only worth it when a stage gets slow |

### 8b. ⬜ M01 probes vs M05 grounded items — the two specs disagree

Raised 2026-08-25. **Not a bug today; a guaranteed duplication the day M05 lands.**

Both modules generate a question from an M01 claim, and neither spec says which
one is supposed to:

| | says |
|---|---|
| M05 §5 `GroundedSource` | `kind="resume_claim"`, `source_id` = **an M1 claim id**, `source_module="M01"` — M05 takes the CLAIM and generates its own item |
| M05 §6.8 step 3 | *"Generate a grounded item on the fly (repo/resume)"* — M05 generating |
| M05 §6.2 | grounding priority puts `resume claim (M1)` second; the prompt gets *"the source artifact"* |
| **M01 `module.json` feeds** | M05 takes *"claim-grounded **probes**, the resume-specific question source"* — M05 consuming what M01 already wrote |

The first three describe M05 regenerating from the claim. The fourth describes
M05 reusing M01's probes. Both cannot be the design.

**Why M01 generating them is still right.** FR-1.10 is P0 and §6.7 is M01's own
stage, and the probes have two consumers that are not M05:

- §2.3 Screen 4, the Claim Map — *"An interviewer will ask:"*. This is the
  payoff screen and the thing students screenshot. It cannot wait on a module
  that does not exist, and Rule 2 forbids it going blank when M05 is down.
- M13, via `expects` — §6.7: *"the key points a good answer covers, which
  becomes the rubric key-points when this question is used in a real round"*.

**What is actually different between the two artifacts:**

| | M01 probe | M05 grounded item |
|---|---|---|
| purpose | diagnosis, shown to the student | instrument, asked in a round |
| shape | question + `expects` + rationale | full package incl. reference answer |
| gates | none (nothing is scored on it) | G1/G4/G5 inline, all five for bank items |
| calibration | none | `theta_eligible=False`, consent_id, `grounded_for_candidate` |
| lifetime | stored with the resume | ephemeral, deleted with the candidate |

So the artifacts are genuinely different. **The generation CALL is not** — same
source, same model, near-identical output, and the day M05 ships there will be
two of them.

**Recommended resolution — M05 wraps rather than regenerates.** M01's probe
becomes M05's candidate stem; M05 adds the package, the gates, the consent
binding and `theta_eligible=False`. That is `module.json`'s version, it makes
one generation instead of two, and it means the student is asked in the round
exactly what the Claim Map warned them they would be asked — which is the whole
emotional arc §2.2 is built on.

Needs M05's owner to agree, and M05 §5's `GroundedSource` to change from
"an M1 claim id" to an M1 probe id, or to carry both.

## 9. Decisions (§15)

**Settled, and the code holds to them.** Both are the kind of decision that
gets quietly reversed by a well-meaning change, so each has a note here and a
comment at the site.

- ✅ **No ATS-style score, anywhere.** The Claim Map summary is a count —
      "12 claims found · 4 look risky" — never a mark. If the placement cell
      insists on one it goes behind a separate tab, out of the main flow.
- ✅ **A STAR rewrite is suggested, never applied.** `POST .../rewrite` returns
      a shape with the student's own facts left as blanks and changes nothing on
      the server. A resume they did not write is one they cannot defend.

**Still open — each needs someone outside this repo:**

- 🟡 Raw PDF retention period. The institution must approve the period.
      `M01_APPROVED_PDF_RETENTION_DAYS` activates the policy and the disclosure endpoint
      reports it. The expiry job previews by default and preserves extracted text and
      evidence when applied.
- 🟡 Whether a placement officer can see an individual student's risky claims.
      **Mechanism built and now operable, decision open.**
      `ShareGrant` — a grant is to somebody named, it expires, and revoking
      leaves a trace. It fails closed: a viewer with no grant gets
      `aggregate_only`. The `…/privacy` screen can now grant, revoke, and show
      what a named viewer would see; it says plainly that with no auth on the
      platform this answers the question rather than enforcing it. The cell
      still has to confirm that is the policy.
- ⬜ Who reviews the unmapped-skill queue, and how often. Proposal: E3,
      weekly, fifteen minutes. The queue is built and served at
      `GET /v1/resumes/{id}/skills`; only the process is undecided.

---

## 10. The real backlog — reachable now

Ordered by what a student would notice first. Nothing here is blocked on
another module; §8 is the list that is.

### Would be visible to a student

- ✅ **Diff screen (FR-1.15).** `DiffPage.tsx`, reachable from the claim map.
      Re-banded claims lead, because "you added a number and this moved out of
      risky" is the most useful thing a re-upload can say.
- ✅ **Editable dates (FR-1.11).** `PATCH /v1/resumes/{id}/dates/{index}`. The
      typed value goes through the same parser that read the document, and one
      that will not parse is refused rather than stored.
- ✅ **Delete a claim (EC-1.17).** `DELETE /v1/resumes/{id}/claims/{cid}`,
      routed through the correction log so AC-1.7 counts it.
- ✅ **Visible focus rings (§8.4).** One `:focus-visible` rule in `theme.css`,
      plus a skip link and a `prefers-reduced-motion` block. Declared once
      because the failure mode is one component being forgotten.
- ✅ **"One thing to fix first" sticky on mobile (§8.3).** Sticky at the
      bottom below `lg`, static in the flow above it.
- ✅ **§8.2 partial states.** "read 3 of 4 clearly",
      "4 of 12 mapped to a concept" — a bare count reads as completeness even
      when a third of the document was unreadable.

### Parse quality

- ✅ **Skill matching step 3 (§6.4).** `rapidfuzz` is installed and wired;
      `normalise.resolve` runs exact → short-token guard → fuzzy, with a
      length-ratio and first-character guard so "Java" never becomes
      "JavaScript". Verified: `Tensorflow 2.x`, `Pythonn`, `Kubernets` and
      `Dynamic Programing` all resolve; `R` and `C` stop at exact.
      **What is still short is the TABLE, not the ladder** — 271 aliases
      against the spec's ~2,000, and no versioned `aliases.yaml`. See §10
      "Parse quality, still open" below.
- ✅ **Typography tier for headings (§6.3).** `documents.py` records
      `line_styles` from font size and weight (`_line_style`, `_body_size`,
      `_type_by_position`), so a heading in a font the lexicon has never seen
      is still scored on how it is SET rather than only on what it says.
- ✅ **PDF table extraction (§6.2.4).** `pdfplumber` reads ruled regions and emits
      `key: value`; appended rather than spliced, so no committed offset moves.
- ✅ **`Spring 2025`, `2 months` (§3.2.3).** Seasons resolve to a month;
      durations are reported as a LENGTH and never as a range, because a
      duration with an invented start date manufactures a timeline gap that is
      not on the resume.
- ✅ **Language detection (EC-1.6).** Script check first, `langdetect` second.
      Flagged and never blocked — a Hindi resume parsed to almost nothing and
      was indistinguishable from an empty one.
- ✅ **An OCR engine.** PaddleOCR + paddlepaddle, in the venv,
      verified reading a scanned page end to end. oneDNN is disabled — Paddle
      raises `ConvertPirAttribute2RuntimeAttribute` on some CPUs and the
      fallback kernels give the same text. An engine that is installed and does
      not RUN now degrades to the same named error as a missing one.

### Operational honesty

- ✅ **`parse_status="failed"` and `parse_error` are now written.** A refused
      upload persists an inactive row saying what was tried and why it stopped,
      so §10's "Everything fails → `parse_status=failed`" is true and
      "which file types fail for real students" is answerable.
- ✅ **PII at rest (FR-1.17, §6.4).** `crypto.py` — a Fernet-encrypted contact
      column keyed on `M01_PII_KEY`, reported at `GET /v1/quality`. The
      restricted database role §6.4 also asks for is a deployment concern and
      is still open.
- 🟡 **Object storage (FR-1.2, §6.1).** `objectstore.py` speaks S3/R2/MinIO and
      `storage.put` uses it when `M01_OBJECT_STORE` is set, falling back to the
      local tree otherwise. What is left needs a bucket to point at, and the
      ClamAV pass — reported at `GET /v1/quality` as `virus_scan: false` rather
      than stubbed, because a `scanned: true` on a file nothing scanned is the
      flag somebody later trusts.
- ✅ **AC-1.7 is reported.** `GET /v1/quality` answers "is the edit rate over
      40%?" directly, and breaks corrections down by target. It also reports
      `failures_by_code`, which is the question the dead `parse_error` column
      could not answer.
- ✅ **Manual QA script (§12).** [QA.md](../QA.md) — nine steps plus a copy
      check, each one a thing a test cannot decide for you.
- ✅ **AC-1.6 is reported.** `GET /v1/quality` carries a `timing` block: p50,
      p95, slowest, and §13's 25 s line evaluated as `over_budget`. OCR reads
      are excluded per the criterion's own wording and counted separately, so
      the exclusion is visible rather than a filter nobody can check.

---

## 11. What is actually left — audited against the spec, 2026-08-25

Every line below was checked against the code, not against this file. Two
entries in §10 carried a ✅ and a body describing something unbuilt; both are
corrected in place. Ordered by what it would cost a student.

### 11.1 The KPI the module is measured on — affordance landed 2026-08-25

**AC-1.8 — *"% of users who run ≥1 defend drill from the Claim Map ≥ 35% (this
is the module's real KPI)"*.** §13 says it outright: *"The KPI to actually watch
is AC-1.8. Parsing accuracy is a means; a student running a drill because they
saw a risky claim is the outcome."*

There is no drill. Not the endpoint §7 lists
(`POST /v1/resumes/{id}/claims/{cid}/drill`), not the button §2.3 Screen 4 puts
on every risky card (`[ Practise defending this (2 min) ]`), not the `Enter`
binding §8.3 asks for. §2.4's quit-trigger table answers *"nothing to do next"*
with *"every risky claim has a 2-minute drill button"* — the counter to its last
quit trigger is the piece that is missing.

The SESSION is blocked on M06 and §8 files it there correctly. The AFFORDANCE
was not, and is now built — a button that says what would happen and which
module it is waiting on is exactly Rule 2. Before it, the Claim Map ended in a
cul-de-sac and the KPI had no numerator at all: not "below target",
unmeasurable.

- ✅ **A drill affordance on every risky claim.** `POST …/claims/{cid}/drill`
      exists and always answers: M06's session when M06 is up, and otherwise
      the questions plus the sentence naming the module. `DrillPanel` renders
      both, "Practise defending this" is the primary action on every card, and
      `Enter` opens it — which is what §8.3 asked for all along.
- ⬜ **The scored session itself.** Needs M06, declared in `module.json` as an
      optional upstream. AC-1.8 can now be COUNTED; whether it clears 35% is a
      question about M06.

### 11.1b ✅ Identity — M01 stops serving every student's data to anyone (2026-08-25)

Not in the original audit because it is not in the spec: M01 has no §-numbered
requirement to authenticate anybody. It was filed as `PLATFORM_TODO.md` item 1
and it was this module's sharpest edge — `GET /contact` has its own route and
its own audit tag *specifically* so "who saw this student's phone number" is
answerable, and the answer was "anyone who guessed a UUID".

- ✅ **`enforce_access` is declared on the ROUTER**, so it runs on every
      endpoint including ones nobody has written yet. `ai_core.identity` makes
      the check one call precisely because a per-route check is one somebody
      omits on the sixteenth endpoint — and a router-level dependency cannot be
      omitted by forgetting.
- ✅ **Ingest is checked in `_ingest`.** `candidate_id` arrives in the BODY
      there, which a dependency reading `path_params` cannot see. Without it a
      student could upload a resume AS somebody else: a WRITE leak, and the
      more surprising of the two.
- ✅ **403 with the reason, not 404.** Pretending the resume does not exist
      would be a lie to the student who owns it, in the module whose whole
      argument is that a fact carries where it came from.
- ✅ **`/deps`, `/capabilities`, `/quality` stay open** — they are about the
      deployment, and `/quality` is aggregate by construction. Gating it would
      make an operator log in to find out whether the parser works.
- ✅ **The frontend says who it is** via `setIdentityHeaders` (core v0.9.1),
      set from the candidate control that already existed.
- 🟡 **It is still the dev shape.** A header naming the candidate, honoured
      only under `AI_AUTH_MODE=dev`. That is the same trust this control always
      had; what changed is that it has one name, is refused in production, and
      the swap for a real session is one call in `candidate.ts`. Login itself
      is `Platform_Shell`'s, and is the open half of PLATFORM_TODO item 1.

`test_access.py` — 14 tests, 12 of them gates — asserts the refusals: eight
routes parametrised so the guard is proven to be the ROUTER's rather than eight
handlers each remembering.

### 11.2 The semantic tier — probes landed 2026-08-25, the rest is open

The spec's pipeline is deterministic-first with an LLM layer on top. **§6.7 now
exists**; §6.3.3, §6.5.3 and §6.4 step 4 still do not.

- ✅ **§6.7 probe generation.** `llm.py` + `probes.py`, on `ai_core.models`
      (Platform_Core v0.8.0 — one roster naming every model all nineteen
      modules call). `openai/gpt-oss-120b` via Groq, four claims concurrently,
      ~4.9 s for a five-bullet resume inside FR-1.18's 25 s. The deterministic
      ladder is the FLOOR: no key, a timeout, a 429, malformed JSON or a probe
      that just restates the bullet all leave the student with the template
      questions, and `generated_by` says which wrote each one. 15 tests, none
      opening a socket.

Still absent, and the rest of this section stands: This is a deliberate and well-argued position — `claims.py`
opens with three reasons and they are good ones — but it is not what §6
describes, and the difference is invisible from outside the code.

| Spec | State | What it costs |
|---|---|---|
| §6.3.3 LLM segmentation when heuristic confidence < 0.6 | ⬜ absent | A resume whose headings the lexicon misses gets no second opinion |
| §6.5.3 LLM claim extraction, one call per section | ⬜ absent | `subject_concepts` are regex hits, not read comprehension; no paraphrase. **This is what would fix the quantifier gap below** |
| §6.7 LLM probe ladder | ✅ **done** | — |
| §6.4 step 4 embedding NN (cosine ≥ 0.86) | 🟡 configured integration | Live provider verification pending. Ambiguous neighbours and unconfirmed concept IDs remain unmapped. |

- ✅ **The quantifier regex (fixed 2026-08-25).** `macro-F1: 0.897`, `AUC of
      0.81` and `72-hour` all extract now — a metric name makes a bare number a
      measurement, and the value/unit separator may be a hyphen. It was a
      SCORING bug, not a copy one: `specificity` and `verifiability` both read
      the quantifier list, so a bullet whose measurement we could not see was
      banded a whole level worse and could take the "one thing to fix first"
      slot from the claim that deserved it.
- ⬜ **§6.5.3 would still subsume it.** A model reading the bullet finds numbers
      no regex can enumerate ahead of time. The regex is the floor either way,
      and it is now a floor worth having.

### 11.3 Parse quality, still open

- ⬜ **The alias table is 271 entries; the spec seeds ~2,000** in a versioned
      `packages/knowledge/ontology/aliases.yaml`. The ladder that consumes it is
      finished and verified. This is the single biggest remaining lever on skill
      recall against real resumes, and it is data entry rather than engineering.
- ⬜ **`has_scope`, `has_method_detail`, `genericness` (§6.6).** Specificity is
      three terms against the spec's five. The missing one that matters is
      `genericness` — a cosine distance from a corpus of generic resume phrases,
      which is what would let "Worked on various modules" score differently from
      a real bullet of the same length.
- ⬜ **`verifiability` sub-terms (§6.6).** The spec distinguishes a verified repo
      (1.00), a URL (0.70), a publication (0.60) and a named organisation
      (0.40). The code has link / quantifier / concept. Publications and named
      orgs are detectable today; `linked_repo_verified` needs M03.
- ⬜ **Claim embeddings.** §5's SQL declares `embedding VECTOR(1024)` with an
      HNSW index, for dedup and M05 retrieval. Nothing writes one — so §3.2.4's
      *"keep both spans linked to one claim group"* is a red flag rather than a
      grouping, and M05 cannot retrieve claims by similarity.

### 11.4 Screens thinner than the spec draws them

- ✅ **`PdfHighlightViewer` (§8.1, §8.3) — landed 2026-08-25.** Click a claim
      and the box is drawn on the page the student actually uploaded.
      Server-side render, because pdf.js over the original bytes would send the
      UNREDACTED document to a browser — the exact artifact FR-1.17 keeps in
      one place. The contact rectangles are filled BEFORE the pixmap is taken,
      so the served image never contained the contact block at any point, and a
      gate test samples every rectangle rather than trusting the call.
      **This needed FR-1.2 fixing first:** `store_artifact` was being passed the
      extracted TEXT, so the uploaded file was discarded at ingest and there was
      no page to render. `source_sha256` / `source_uri` now hold the file, and
      deletion removes both blobs.
- ✅ **Screen 3 groups by section — landed 2026-08-25.** Bullets, dates and
      skills now live inside the section they belong to, so correcting a heading
      and correcting what it contains happen in one place.
      **Honestly: a SECTION, not a project.** §2.3 draws "Crop Disease
      Detection" with its own tech chips; M01 finds the Projects block and does
      not yet split it into individual projects. Containment is by character
      offset, the same span arithmetic everything else rests on. The
      per-project split is below.
- ⬜ **Split a projects/experience block into individual entries.** The
      remaining half of §2.3's card: a title, its dates, its tech, its bullets.
      Real extraction work — entry detection inside a section — not a UI
      change, which is why the grouping above stops at the section.
- ⬜ **The per-section "I couldn't read this one" affordance (§2.3, §8.2).**
      *"⚠ I couldn't read one section clearly (page 2, bottom). [Show me]
      [It's not important]"*, and §8.2's ConfirmationEditor error column asks for
      per-section retry. `parse_notes` says it once at the top of the page
      instead, so it cannot be dismissed or jumped to.
- ⬜ **Camera-scan path (§8.4).** *"Many students only have a printed resume.
      Scan → OCR → same pipeline. Worth building; it removes a real blocker."*
      OCR is installed and works end to end; the dropzone has no capture path.

### 11.5 Operational

- ⬜ **ClamAV (§6.1).** Reported honestly as `virus_scan: false` rather than
      stubbed. Still a gap, and it sits on the path a stranger's file takes.
- 🟡 **An object-storage bucket (FR-1.2).** The code speaks S3/R2/MinIO; there
      is nothing to point it at, and `retention_class=transcripts_evaluations`
      is set nowhere.
- ⬜ **The restricted database role for the contact table (§6.4).** The column is
      encrypted; the role that should be the second lock is a deployment concern
      nobody owns yet.
- ⬜ **AC-1.9 as a CI scan.** *"Zero PII in any model call — verified by a CI
      scan of trace payloads."*  There is a unit test asserting redaction and no
      scan of trace payloads, because there are no traces and no model calls. It
      becomes real the day §11.2 does.
- ⬜ **Async worker and `202 Accepted` (§7, §10).** §7 documents the upload as
      returning 202; it returns 201 with a finished parse. §10's *"worker crashes
      mid-parse → idempotency key resumes from the last completed stage"* has
      nothing to resume. Correctly deferred while parsing is fast — but §7
      currently describes an API that does not exist, and `/stream` replays a
      finished parse rather than narrating a live one. Both are honest in the
      code and wrong in the spec.

### 11.6 The one that is not code

- ⬜ **Real resumes for the golden set.** Unchanged, and still the largest single
      item. The corpus is synthetic, written by the same hand as the parser, so
      AC-1.3 / AC-1.4 / AC-1.5 read 1.000 as regression floors and are **not**
      the acceptance measurement they are labelled as. Everything else in §11 is
      judgement about a design; this is the only entry where a number on the
      release checklist is not measuring what it says it measures.

### 11.7 ✅ The Claim Map became a workspace (2026-08-25)

Rebuilt against a competitor read-through (Resume Worded). Its **layout** is
better than what §2.3 draws and its **content** is exactly what §2.3 forbids, so
the layout was taken and the scoring ring was not.

**What was wrong.** §2.3 draws five screens and four of them genuinely are
screens — upload, the narrated parse, the confirmation pass, the no-resume path
each ask for one thing and get out of the way. The Claim Map is not a screen. It
is a place a student *works*, moving between a claim, the questions it invites,
and the line in their own document it came from. Rendering it as a reading
column made the document a 22rem panel beside the map and, below `lg`, under it
— so §8.3's *"click a claim → the original highlights that exact bullet"* fired
somewhere the student was not looking. **The feature worked perfectly and was
invisible**, which is the same failure the focus rings had before they were
fixed in `theme.css`.

- ✅ **Two layouts, chosen by route.** `AppShell` matches `/resumes/:id` exactly
      and gives it the viewport; everything else keeps the reading column. On
      the path rather than through a context because the shell wraps `<Routes>`
      and an effect would render the wrong layout for one frame on the module's
      most important screen. `lg:` only — below that the panes stack, per §8.4.
- ✅ **Three panes** (`ResumeWorkspace`): rail · claims · document, each with
      its own scrollbar. The document is now permanently in view, which is the
      whole point.
- ✅ **The rail is a navigator, not a second list.** Counts, filters, and the
      *"one thing to fix first"* card — which finally sits somewhere that does
      not scroll away exactly when the student starts reading what it points at.
- ✅ **Group by risk OR by section.** Risk answers *"what do I fix first"*;
      section answers *"how does my Projects block hold up"*, which is the
      student's own model of their document. Free — claims already carry
      `section_id`. `SECTION_STAKE` says what an interviewer does with each
      section, and the brief counts the probes already generated for it, so
      *"what would they ask me about this section"* is answered from data the
      module already had.
- ✅ **`SourceHighlight` takes a LIST of spans.** `RedFlag.spans` has always
      been plural — a chronology conflict is a statement about two dates and
      lighting one of them explains nothing. Overlapping ranges are merged, so
      two highlights sharing a character cannot render nested `<mark>`s and a
      third, darker band that means nothing.
- ✅ **`Btn` stops eating `className`.** It spread props and *then* set
      className, silently discarding whatever a caller passed.
- ✅ **`sections.ts` owns the section labels.** The confirmation editor had its
      own copy; three screens name these now, and the bands' own rule applies —
      a second definition is how one screen says "Extras" while the one beside
      it says "Extra-curricular".
- ✅ **The three meta screens moved out of the diagnosis.** `how this was read`
      / `what changed` / `who can see this` were ghost buttons above the claim
      list, competing with it for the first thing a student looks at. They are
      questions *about the document*, so they sit under it.

**Still open, and unchanged by this:** the `bbox` overlay in §11.4 (the highlight
is still drawn over `redacted_text`, deliberately — FR-1.17 keeps the unredacted
original inside the module), Screen 3's project tree, the per-section "I could
not read this one" affordance, and the camera-scan path.

**Not taken from the reference, on purpose:**

- ⛔ **The `85 OVERALL` ring.** §2.3's microcopy table forbids `ATS score: 62`
      outright and §15 decision 1 recommends there is never a total on this
      screen. A single number is the most memorable thing on a page and the
      least defensible — the same argument M15 §6.10 makes for killing
      *"62% ready"*. It is also the moment the module becomes a commodity ATS
      checker with a hundred competitors instead of the thing that tells a
      student what a panel will attack.
- ⛔ **`Unlock full report` / locked rows.** Gating a student's own diagnostic
      breaks the disclosure rule that a student always sees everything held
      about them, and in a placement-cell deployment it is indefensible.
- ⛔ **`Mark as Fixed`.** M01 has `Rewrite it` and `Edit the bullet`, which
      change the document rather than the checkbox beside it.
