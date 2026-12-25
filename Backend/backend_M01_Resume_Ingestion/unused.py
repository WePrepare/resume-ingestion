"""A resume nobody has used for 12 months is deleted, after reminders (25 Dec 2026).

The owner's rule: a student deletes a resume themselves whenever they like, and one that has not
been used for 12 months is deleted for them, with a reminder every week in the last month and
every day in the last week.

**Used** means the student opened that resume, changed it, uploaded it again, or was interviewed
on it: any request, as that student, for a route that names the resume. Seeing it in the list is
not using it. Using it during the reminders cancels them and starts the 12 months again.

**Nobody loses a resume without being told.** The reminders are what move the deletion date, not
the calendar alone: the date is fixed when the first reminder has gone out, at least four weeks
ahead, and nothing is deleted unless one also went out in the last week. The server is off part of
the day and may be off for weeks, and mail can fail; then the date moves on instead.

M01 does not know anyone's email, so it does not send anything. The shell's server does (only it
knows who signed in with which address): it asks `sweep` what is due, sends it, and says so with
`reminded`.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

from sqlalchemy.exc import SQLAlchemyError
from sqlmodel import Field, Session, SQLModel, select

from .models import Resume
from .retention import UNUSED_DAYS

log = logging.getLogger("uvicorn.error")

#: The last month: four weekly reminders, the fourth opening the last week.
NOTICE_DAYS = 28
WEEK = 7


class ResumeUse(SQLModel, table=True):
    """When a resume was last used, and the reminders sent since. No row: not used since upload."""

    __tablename__ = "m01_resume_use"

    resume_id: uuid.UUID = Field(primary_key=True)
    candidate_id: uuid.UUID = Field(index=True)
    last_used_on: date
    #: Set when the first reminder has been sent, and what every later one counts down to.
    delete_on: date | None = None
    reminded_on: date | None = None


@dataclass(frozen=True)
class Reminder:
    """One reminder to send today."""

    resume_id: uuid.UUID
    candidate_id: uuid.UUID
    filename: str | None
    delete_on: date
    days_left: int


def today_utc() -> date:
    return datetime.now(UTC).date()


def _state(session: Session, resume: Resume) -> ResumeUse:
    """The resume's row, or an unsaved one dated from its upload."""
    return session.get(ResumeUse, resume.id) or ResumeUse(
        resume_id=resume.id,
        candidate_id=resume.candidate_id,
        last_used_on=resume.created_at.date(),
    )


def mark_used(session: Session, resume: Resume, *, today: date | None = None) -> None:
    """The student used this resume. At most one write a day; a failure never stops the request."""
    today = today or today_utc()
    use = _state(session, resume)
    if use.last_used_on >= today and use.delete_on is None:
        return
    use.last_used_on, use.delete_on, use.reminded_on = today, None, None
    try:
        session.add(use)
        session.commit()
    except SQLAlchemyError as error:
        # Two first requests at once, or a busy database: the next request records it.
        session.rollback()
        log.warning("M01 could not note that a resume was used: %s", type(error).__name__)


def scheduled_deletion(use: ResumeUse) -> date:
    """The day this resume goes if nobody uses it: at the earliest, 12 months after its last use."""
    return use.delete_on or use.last_used_on + timedelta(days=UNUSED_DAYS)


def _reminder(use: ResumeUse, today: date) -> date | None:
    """If a reminder is due today, the deletion date it should name."""
    if use.delete_on is None:
        planned = scheduled_deletion(use)
        if (planned - today).days > NOTICE_DAYS:
            return None
        return max(planned, today + timedelta(days=NOTICE_DAYS))
    if use.reminded_on is not None and use.reminded_on >= today:
        return None
    left = (use.delete_on - today).days
    if left <= 0:
        # Not deleted, so the last week passed with no reminder (`_expired`): it starts again.
        return today + timedelta(days=WEEK)
    since = (today - use.reminded_on).days if use.reminded_on else WEEK
    return use.delete_on if left <= WEEK or since >= WEEK else None


def _expired(use: ResumeUse, today: date) -> bool:
    """Its day has come, and the student heard about it in the week before."""
    return (
        use.delete_on is not None
        and use.reminded_on is not None
        and use.delete_on <= today
        and use.reminded_on >= use.delete_on - timedelta(days=WEEK)
    )


def sweep(
    session: Session, delete: Callable[[Resume], None], *, today: date | None = None
) -> tuple[int, int, list[Reminder]]:
    """Delete what has run out; return how many went, how many could not, and the reminders due.

    A failed upload holds no document, only its file name, so there is nothing to warn about: it
    goes after the same 12 months without a reminder.
    """
    today = today or today_utc()
    oldest = datetime.combine(
        today - timedelta(days=UNUSED_DAYS - NOTICE_DAYS - 1), datetime.min.time(), UTC
    )
    deleted = failed = 0
    reminders: list[Reminder] = []
    # Nothing uploaded more recently can be due, so a year's uploads are never read here.
    ids = session.exec(select(Resume.id).where(Resume.created_at < oldest)).all()
    for resume_id in ids:
        resume = session.get(Resume, resume_id)
        if resume is None:
            continue
        use = _state(session, resume)
        nothing_held = resume.parse_status == "failed" and scheduled_deletion(use) <= today
        if nothing_held or _expired(use, today):
            try:
                delete(resume)
                deleted += 1
            except Exception as error:  # noqa: BLE001 - one stuck file must not keep the rest
                session.rollback()
                failed += 1
                log.warning("M01 could not delete an unused resume: %s", type(error).__name__)
            continue
        if resume.parse_status == "failed":
            continue
        delete_on = _reminder(use, today)
        if delete_on is not None:
            reminders.append(
                Reminder(
                    resume_id=resume.id,
                    candidate_id=resume.candidate_id,
                    filename=resume.filename,
                    delete_on=delete_on,
                    days_left=(delete_on - today).days,
                )
            )
    return deleted, failed, reminders


def reminded(session: Session, resume: Resume, *, today: date | None = None) -> ResumeUse:
    """Today's reminder reached the student. Saying it twice, or when none was due, changes nothing."""
    today = today or today_utc()
    use = _state(session, resume)
    delete_on = _reminder(use, today)
    if delete_on is not None:
        use.delete_on, use.reminded_on = delete_on, today
        session.add(use)
        session.commit()
        session.refresh(use)
    return use


def forget(session: Session, resume_id: uuid.UUID) -> None:
    """The resume is being deleted: its row goes in the same transaction."""
    use = session.get(ResumeUse, resume_id)
    if use is not None:
        session.delete(use)
