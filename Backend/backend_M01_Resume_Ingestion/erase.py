"""Erase one student: M01's part of Settings' "Delete everything" (2026-12-10).

Settings promised "delete all of it" and called only M04, so every resume stayed here: the text,
the uploaded file, contacts, tailored copies, the library and the correction log. This removes
every row M01 holds about the student, and the stored files, under the same rule as deleting one
resume: a file two students uploaded byte for byte is one object, and it goes only when no other
resume still cites it.

The tables are found from the schema, not listed: a row with this `candidate_id`, or keyed by one
of the student's resumes (`resume_id`) or tailored copies (`tailored_id`). A table added later is
covered without touching this file.
"""

from __future__ import annotations

import uuid

from sqlalchemy import delete, inspect, or_
from sqlalchemy import select as sa_select
from sqlmodel import Session, SQLModel, select

from . import storage
from .models import Resume

#: Rows keyed by one of the student's rows elsewhere: column -> the table that row is in.
PARENTS = {"resume_id": "resumes", "tailored_id": "m01_tailored"}


def erase(db: Session, candidate_id: uuid.UUID) -> dict[str, int]:
    """Delete everything M01 holds on `candidate_id`. Returns rows removed per table."""
    resumes = db.exec(select(Resume).where(Resume.candidate_id == candidate_id)).all()
    blobs = {
        (r.content_sha256, r.source_sha256, "pdf" if r.mime == "application/pdf" else "docx")
        for r in resumes
    }
    present = set(inspect(db.get_bind()).get_table_names())
    tables = [t for t in SQLModel.metadata.sorted_tables if t.name in present]
    owned: dict[str, list] = {}
    for name in set(PARENTS.values()):
        table = SQLModel.metadata.tables.get(name)
        if table is not None and name in present:
            owned[name] = list(
                db.execute(
                    sa_select(table.c.id).where(table.c.candidate_id == candidate_id)
                ).scalars()
            )
    removed: dict[str, int] = {}
    for table in reversed(tables):
        found = []
        if "candidate_id" in table.c:
            found.append(table.c.candidate_id == candidate_id)
        for column, parent in PARENTS.items():
            if column in table.c and owned.get(parent):
                found.append(table.c[column].in_(owned[parent]))
        if not found:
            continue
        count = db.execute(delete(table).where(or_(*found))).rowcount or 0
        if count:
            removed[table.name] = count
    db.commit()

    files = 0
    for text_digest, source_digest, suffix in blobs:
        if (
            text_digest
            and db.exec(select(Resume).where(Resume.content_sha256 == text_digest)).first() is None
        ):
            files += bool(storage.remove(text_digest))
        if (
            source_digest
            and db.exec(select(Resume).where(Resume.source_sha256 == source_digest)).first() is None
        ):
            files += bool(storage.remove_bytes(source_digest, suffix=suffix))
    if files:
        removed["stored_files"] = files
    return removed
