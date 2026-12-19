"""Erasing a student (2026-12-10): Settings' "Delete everything" reaches M01.

It called only M04, and every resume stayed here: the text, the uploaded PDF, the contact block,
tailored copies and the library. These pin what the erase removes, that a file another student
also uploaded stays for them, and who may ask (the student and an admin, nobody else).
"""

from __future__ import annotations

import uuid

from backend_M01_Resume_Ingestion import storage
from backend_M01_Resume_Ingestion.models import Resume
from sqlalchemy import func, inspect
from sqlalchemy import select as sa_select
from sqlmodel import SQLModel
from test_pages import _upload


def _rows_about(session, who: uuid.UUID) -> int:
    present = set(inspect(session.get_bind()).get_table_names())
    total = 0
    for table in SQLModel.metadata.sorted_tables:
        if table.name in present and "candidate_id" in table.c:
            total += session.execute(
                sa_select(func.count()).select_from(table).where(table.c.candidate_id == who)
            ).scalar_one()
    return total


def _student(who: uuid.UUID) -> dict[str, str]:
    return {"X-Role": "student", "X-Candidate-Id": str(who)}


def test_a_student_erases_every_resume_and_file(client, session, m04_up):
    m04_up()
    me = uuid.uuid4()
    first = _upload(client, str(me))
    digest = session.get(Resume, uuid.UUID(first["id"])).source_sha256
    assert storage.get_bytes(digest, suffix="pdf") is not None
    assert _rows_about(session, me) > 0

    response = client.delete(f"/v1/resumes/candidate/{me}", headers=_student(me))

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["module"] == "M01"
    assert body["deleted"]["resumes"] == 1
    session.expire_all()
    assert _rows_about(session, me) == 0
    assert storage.get_bytes(digest, suffix="pdf") is None, "the uploaded file survived"


def test_a_file_another_student_uploaded_stays_for_them(client, session, m04_up):
    m04_up()
    me, other = uuid.uuid4(), uuid.uuid4()
    _upload(client, str(me))
    theirs = _upload(client, str(other))  # the same bytes: one stored object
    digest = session.get(Resume, uuid.UUID(theirs["id"])).source_sha256

    assert client.delete(f"/v1/resumes/candidate/{me}", headers=_student(me)).status_code == 200

    session.expire_all()
    assert session.get(Resume, uuid.UUID(theirs["id"])) is not None
    assert storage.get_bytes(digest, suffix="pdf") is not None, "the other student lost their file"


def test_nobody_else_may_erase_a_student(client, session, m04_up):
    m04_up()
    me = uuid.uuid4()
    _upload(client, str(me))
    stranger = client.delete(f"/v1/resumes/candidate/{me}", headers=_student(uuid.uuid4()))
    officer = client.delete(
        f"/v1/resumes/candidate/{me}",
        headers={"X-Role": "placement_officer", "X-Candidate-Id": "po-1"},
    )
    assert stranger.status_code == 403
    assert officer.status_code == 403
    session.expire_all()
    assert _rows_about(session, me) > 0
