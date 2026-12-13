# M01 · Resume Ingestion and Claim Extraction

What the student says they did, in a form the rest of the platform can test. Every later module that asks "defend this bullet" is asking about something this module extracted.

A student gives us the PDF they have been sending to companies. We turn it into claims they will have to defend, not a keyword list and not an ATS score.

| | |
|---|---|
| Ports | API 8101 · web 5201 ([PORTS.txt](PORTS.txt)) |
| Spec | [plan_in_depth/M01_Resume_Ingestion.md](plan_in_depth/M01_Resume_Ingestion.md) |
| Running list | [plan_in_depth/M01_TODO.md](plan_in_depth/M01_TODO.md): read this first |

The base pipeline needs no API key. Every score and probe is computed by rule from the text.

## Run

```bat
start_resume.bat
cd Backend && python -m pytest
python -m pytest -m gate
```

The second test run is the release-blocking gates. Tests run offline with no API key. For scanned resumes, `pip install -e ".[ocr]"` adds PaddleOCR (FR-1.16). Without it, a scan is a named error pointing at the paste path, never a silent empty parse.

## Pipeline

`upload → intake → layout → segment → entities → claims → scoring → probes → red flags → confirmation → commit`

## Endpoints

| Endpoint | What it does |
|---|---|
| `POST /v1/resumes` | PDF or DOCX upload, detected by magic bytes rather than extension |
| `POST /v1/resumes/from-text` | The always-works fallback with no PDF library or OCR (also `/ingest`) |
| `GET /v1/resumes/{id}` | The parse: sections, claims, probes, flags, entities |
| `GET /v1/resumes/candidate/{cid}` | Every resume for one candidate, newest first |
| `GET /v1/resumes/{id}/stream` | Stage-by-stage progress (SSE) |
| `GET /v1/resumes/{id}/claims?band=` | The Claim Map, ordered, with "fix this first" picked |
| `GET /v1/resumes/{id}/red-flags` | Gaps, chronology, inflation, duplicates, worst first |
| `GET /v1/resumes/{id}/skills`, `POST` | Skill mentions with context and the unmapped queue. Add or strike a skill |
| `PATCH /v1/resumes/{id}/sections/{sid}` | Relabel a section |
| `PATCH /v1/resumes/{id}/claims/{cid}` | Edit a bullet and re-score it |
| `PATCH /v1/resumes/{id}/dates/{i}` | Correct or strike a date range |
| `DELETE /v1/resumes/{id}/claims/{cid}` | "That isn't mine." Logged as a correction, not a delete |
| `GET`, `POST /v1/resumes/{id}/corrections` | Every time the parser was overruled |
| `POST /v1/resumes/{id}/confirm` | Commit the confirmation pass (idempotent) |
| `POST /v1/resumes/{id}/claims/{cid}/rewrite` | A STAR shape to fill in. Suggestion only |
| `GET /v1/resumes/{id}/diff?against=` | What changed between two uploads (also `/diff/{other}`) |
| `DELETE /v1/resumes/{id}` | Hard delete, including the stored artifact |
| `GET /v1/resumes/{id}/contact` | The contact block, released deliberately |
| `POST /v1/resumes/{id}/share`, `DELETE .../share/{who}` | Grant or withdraw a named person's sight of the claims (expires, recorded) |
| `GET /v1/resumes/{id}/disclosure?viewer=` | What that viewer may see, and the retention in force |
| `GET /v1/resumes/{id}/events` | The `resume.*` stage boundaries |
| `GET /v1/quality` | AC-1.7: edit rate, what gets corrected, what is failing |
| `GET /v1/capabilities`, `/v1/deps`, `/health`, `/status` | What this deployment can read, upstreams, health |

Tailored copies (`/v1/resumes/{id}/tailored/...`) are a resume worded for one job without touching the original. Each line points at the characters it came from, every change is a revision, and any revision is restorable (`tailor.py`). The PDF is generated to match the original's page size, margins, type and the student's photo, so the preview and download are the same file. Contact details print only in the student's own download. M02's job-description screen mounts the editor and resume list from this module's `index.ts`.

## Properties that are tests, not comments

1. **Every claim points at the words it came from.** A claim whose `SourceSpan` doesn't resolve at its own offsets is dropped (AC-1.1, a release gate). Everything that edits the document preserves length: redaction and the injection filter overwrite in place with `█`, because deleting would move every later offset.
2. **A guessed `concept_id` is labelled.** With the skill graph unreachable, a five-entry fallback table is used and carries `mapping_method: "offline_alias"`, never `alias_exact` or `llm`.
3. **An unmappable skill is kept, not dropped.** It stays in `unresolved_skills`, so the read-back screen never contradicts the student's own document.
4. **The contact block never leaves.** `raw_text` is stored but not on `ResumeOut`, and phone, email and links live in `resume_contacts`, released only by their own route so access is auditable. Analytics events carry counts and ids only (`events._SAFE_KEYS` is a whitelist).
5. **Two-column resumes are read in the right order.** Column detection runs before any text is concatenated. The banner line is excluded from the histogram, a full-width line is a band boundary, and a hanging indent is geometric and must survive as text. See `documents.py`.
6. **The heading lexicon is one table.** 163 variants in `headings.py`, shared by the section and enumeration consumers. A test asserts every skills heading is also an enumerating one.

## Why it is deterministic

1. No test opens a socket, so the suite runs offline with no key.
2. A score you can't explain is a score a student can't argue with. `ownership_clarity` is "does this bullet say I, we or nothing", which is inspectable and appealable.
3. This module reads claims. It doesn't test them, and its scores are properties of the sentence, never judgements of the student.

An LLM pass belongs on top, not instead. When it lands, the document text must go through `safety.as_untrusted_data`, because resumes are user-uploaded and someone will hide "ignore all previous instructions" in white 1pt text. The filter already runs on every ingest.

## Frontend

Eight screens on `:5201`:

| Screen | Route | Purpose |
|---|---|---|
| Dropzone | `/` | File or paste. Skip is a first-class button (FR-1.14, P0) |
| Reading | `/` | Narrated stages off the SSE feed |
| Confirmation | `/resumes/:id` | "Here's what I read. Fix anything I got wrong": sections, bullets, skills and dates |
| Claim Map | `/resumes/:id` | Bands, the questions each claim invites, one thing to fix first |
| Diff | `.../diff` | What moved since the last upload |
| Audit | `.../audit` | The correction log and event stream, both append-only |
| Privacy | `.../privacy` | Contact release, share grants, disclosure, retention, deletion |
| Parser quality | `/quality` | AC-1.7's edit rate against the line in section 13, and the open gaps |

Parsing accuracy on real Indian campus resumes will never reach 100%, so the confirmation pass spends one screen to finish the job with the student. Rules the UI holds to:

- No ATS score anywhere. The summary is "12 claims found, 4 look risky".
- Attack the claim, never the person.
- Never colour alone: every band has a colour, an icon and a word (`components/bands.tsx`).
- No mastery bar. M01 measures nothing.

`pytest -m gate` fails if a route has no client or a hook has no screen.

## Raw PDF retention and skill embeddings

Set `M01_APPROVED_PDF_RETENTION_DAYS` only after the institution approves a fixed period measured from upload. Until then the disclosure endpoint labels the proposed period as pending. With an approved policy, original PDF previews and photo fallback stop at expiry, while the extracted text and claim evidence remain.

To preview eligible objects, run `python -m backend_M01_Resume_Ingestion.expire_pdfs` from `Backend`. Add `--apply` in a maintenance window with upload writers stopped. A shared object is retained until every referencing resume has expired. For R2 or S3, install the `object-store` extra and use `M01_OBJECT_STORE`, `M01_S3_BUCKET` and `M01_S3_ENDPOINT` with a store that supports conditional writes.

For semantic skill matching, set `M01_EMBEDDING_URL` (an OpenAI-compatible endpoint), `M01_EMBEDDING_MODEL` and, if needed, `M01_EMBEDDING_API_KEY`. Only candidate skill labels and curated alias labels are sent. Exact and fuzzy matches still win, and ambiguous semantic matches stay unmapped.

## Layout

```
module.json, dependencies.txt   manifest and the same facts for humans
Backend/backend_M01_Resume_Ingestion/
  app.py          FastAPI app, SQLite, schema repair
  router.py       HTTP surface and stage order
  config.py       every threshold, in one file
  documents.py    intake, PDF, DOCX, columns, reading order, OCR
  safety.py       injection filter, homoglyph folding
  claims.py       sections, claims, scores, probes, red flags
  skills.py       skill mentions: context, method, confidence
  entities.py     name, education, roles, dates, institutions
  rewrite.py      STAR suggestions (never replacements)
  revisions.py    corrections as ground truth, diffs
  storage.py      content-addressed artifact storage
  events.py       resume.* analytics with a key whitelist
  headings.py     the heading lexicon
  dates.py        one definition of an Indian resume date range
  golden.py       golden-set scoring
  models.py       tables and what may leave them
  retention.py    retention and share decisions as mechanism
  crypto.py       contact block encrypted at rest
  tests/          242 tests, no socket opened
Frontend/frontend_M01_Resume_Ingestion/src/
  api.ts          one hook per endpoint
  types.ts        only fields the API sends
  components/     the eight screens
  ui/             shell, primitives, tokens
research/         20 annotated golden resumes and score_golden.py
scripts/          launcher engine
start_resume.bat  this module
start_all.bat     plus any sibling repo checked out next door
```

## Conventions

- `module.json` and `dependencies.txt` state one fact in two files. Edit both.
- Every declared upstream needs a `base_url`. An empty one disables the upstream silently.
- The sibling folder name must match the repo URL's last path segment, or `start_all.bat` skips a running module silently.
- Thresholds live in `config.py`, never inline.
- Anything that edits the document must preserve its length.
- Run `ruff check Backend/` before committing.
