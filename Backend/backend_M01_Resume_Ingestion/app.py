from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from ai_core import capacity
from ai_core.modules_meta import ModuleStatus, module_status
from ai_core.schema_repair import ensure_schema
from ai_core.signed_identity import install_from_env
from ai_core.student_keys import ActingStudentMiddleware
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import event
from sqlalchemy.engine import make_url
from sqlmodel import SQLModel, create_engine

from backend_M01_Resume_Ingestion import retention
from backend_M01_Resume_Ingestion.router import router
from backend_M01_Resume_Ingestion.tailored_api import router as tailored_router

log = logging.getLogger("uvicorn.error")

#: SQLite here by default; `M01_DATABASE_URL` points it elsewhere (Postgres in a
#: deployment), as every later module already allows. The SQLite-only
#: `check_same_thread` argument is passed only to SQLite.
#:
#: The default file sits in Backend/ wherever the server is started from, as
#: in every later module. A bare `sqlite:///dev_m01.db` followed the working
#: directory: started from the repo root, M01 quietly opened a second, empty
#: database there and every resume a student had uploaded seemed gone.
BACKEND = Path(__file__).resolve().parents[1]
DATABASE_URL = os.getenv("M01_DATABASE_URL", f"sqlite:///{(BACKEND / 'dev_m01.db').as_posix()}")
SQLITE = DATABASE_URL.startswith("sqlite")
engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False} if SQLITE else {},
    # A SQLite file: nobody waits for a connection (`ai_core.capacity` says why).
    **(capacity.sqlite_pool() if SQLITE and make_url(DATABASE_URL).database else {}),
)
if SQLITE:

    @event.listens_for(engine, "connect")
    def _pragmas(dbapi, _record) -> None:  # noqa: ANN001
        """As every other module: readers don't stop a writer, and a second writer waits."""
        cursor = dbapi.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA busy_timeout=30000")
        cursor.close()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # With IDENTITY_SECRET set (the shell's), only the shell's signed X-Identity names
    # a caller; X-Role and X-Candidate-Id no longer do (FINDINGS B2). A deployment sets
    # AI_REQUIRE_SIGNED_IDENTITY=1 so a missing secret stops the boot, here, loudly.
    install_from_env()
    # Requests here wait for a model. They wait in threads, so there must be enough of them.
    capacity.install()
    retention.approved_days()
    SQLModel.metadata.create_all(engine)
    log.info("M01 database tables created.")

    # `create_all()` creates missing TABLES and never alters an existing one,
    # so adding a field leaves every database that predates it one column
    # short and the next insert 500s — a broken page on a working machine,
    # caused by pulling. This module learned that the hard way when the claim
    # pipeline added five columns to `resumes`.
    #
    # Additive only: `ensure_schema` never drops, renames or retypes, and a
    # column it cannot add safely is reported and skipped rather than guessed.
    for change in ensure_schema(engine):
        log.info("M01 schema repair: %s", change)

    yield


app = FastAPI(title="M01 — Resume Ingestion & Claim Extract", version="0.1.0", lifespan=lifespan)

#: Loopback origins only. Browsers reach this API through a same-origin proxy
#: (the platform shell, or this module's own Vite dev server), so CORS is never
#: what lets the product work. Open to every origin ("*") with the identity
#: headers allowed, any website a student had open could call this API on
#: their machine and claim to be anyone (Deployment_Analysis FINDINGS B4).
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"https?://(localhost|127\.0\.0\.1)(:\d+)?",
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

#: A student's request is their work: its model calls use their own Groq key when they
#: saved one (`ai_core.student_keys`), and only theirs with STUDENT_KEYS=required.
app.add_middleware(ActingStudentMiddleware)

app.include_router(router)
# Tailored copies (2026-11-17): one resume worded for one job, the original untouched.
app.include_router(tailored_router)


@app.get("/status", response_model=ModuleStatus, tags=["meta"])
def status() -> ModuleStatus:
    """What the PLATFORM registry says this module is.

    Deliberately not this module's own opinion of itself: the registry in
    Platform_Core is what the shell and the gateway read, and the two
    disagreeing is worth being able to see in one request.
    """
    return module_status("M01")


@app.get("/health", tags=["meta"])
def health() -> dict[str, str]:
    return {"status": "ok", "module": "M01"}
