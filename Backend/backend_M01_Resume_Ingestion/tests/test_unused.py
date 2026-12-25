"""A resume unused for 12 months goes, after weekly and then daily reminders (`unused.py`)."""

import uuid
from datetime import UTC, date, datetime, timedelta

import pytest
from backend_M01_Resume_Ingestion import router, storage, unused
from backend_M01_Resume_Ingestion.models import LibraryItem, Resume
from sqlmodel import select

UPLOADED = date(2027, 1, 1)
A_YEAR = UPLOADED + timedelta(days=365)
#: A week before the first reminder. The months before it are asked about in one test.
NEARLY = A_YEAR - timedelta(days=35)
TEXT = "PROJECTS\n- Built a route planner in Python used by 300 students.\n"


@pytest.fixture
def clock(monkeypatch):
    """`clock(day)` moves the module's idea of today."""

    def move(day: date) -> None:
        monkeypatch.setattr(unused, "today_utc", lambda: day)

    move(UPLOADED)
    return move


@pytest.fixture
def resume(client, m04_up, session, clock) -> Resume:
    m04_up()
    student = uuid.uuid4()
    made = client.post(
        "/v1/resumes/from-text", json={"candidate_id": str(student), "raw_text": TEXT}
    )
    assert made.status_code == 201, made.text
    row = session.get(Resume, uuid.UUID(made.json()["id"]))
    row.created_at = datetime.combine(UPLOADED, datetime.min.time(), UTC)
    session.add(row)
    session.commit()
    return row


def as_student(resume: Resume) -> dict[str, str]:
    return {"X-Role": "student", "X-Candidate-Id": str(resume.candidate_id)}


ADMIN = {"X-Role": "admin", "X-Candidate-Id": "admin:shell"}


def sweep(client) -> dict:
    answer = client.post("/v1/resumes/unused/sweep", headers=ADMIN)
    assert answer.status_code == 200, answer.text
    return answer.json()


def live_through(
    client, clock, first: date, last: date, *, off=lambda day: False, mail=lambda day: True
):
    """Every day the server is on, twice a day: what is due is sent, and confirmed if it went.
    Returns the days a reminder arrived, and the day the resume was deleted."""
    arrived, gone = [], None
    day = first
    while day <= last and gone is None:
        clock(day)
        if not off(day):
            for _ in range(2):
                found = sweep(client)
                if found["deleted"]:
                    gone = day
                for due in found["reminders"]:
                    if mail(day):
                        arrived.append((due["days_left"], due["delete_on"]))
                        sent = client.post(
                            f"/v1/resumes/unused/{due['resume_id']}/reminded", headers=ADMIN
                        )
                        assert sent.status_code == 204
        day += timedelta(days=1)
    return arrived, gone


def test_weekly_in_the_last_month_then_daily_in_the_last_week(client, clock, resume, session):
    arrived, gone = live_through(client, clock, NEARLY, A_YEAR + timedelta(days=5))
    assert [left for left, _ in arrived] == [28, 21, 14, 7, 6, 5, 4, 3, 2, 1]
    assert {day for _, day in arrived} == {A_YEAR.isoformat()}
    assert gone == A_YEAR
    session.expire_all()
    assert session.exec(select(Resume)).all() == []
    assert session.exec(select(unused.ResumeUse)).all() == []


def test_nothing_is_said_for_eleven_months(client, clock, resume):
    for days in (0, 1, 30, 100, 200, 300, 336):
        clock(UPLOADED + timedelta(days=days))
        assert sweep(client) == {"deleted": 0, "failed": 0, "reminders": []}, days
    clock(UPLOADED + timedelta(days=337))
    assert [due["days_left"] for due in sweep(client)["reminders"]] == [28]


def test_the_text_goes_and_the_library_stays(client, clock, resume, session):
    digest = resume.content_sha256
    assert storage.get(digest)
    live_through(client, clock, NEARLY, A_YEAR)
    session.expire_all()
    assert storage.get(digest) is None
    assert session.exec(select(LibraryItem)).all(), "deleting a resume is not forgetting the work"


@pytest.mark.parametrize("opened", ["/v1/resumes/{id}", "/v1/resumes/{id}/claims"])
def test_opening_it_starts_the_12_months_again(client, clock, resume, opened):
    """The second route is what an interview reads, as the student."""
    late = A_YEAR - timedelta(days=3)
    arrived, _ = live_through(client, clock, NEARLY, late)
    assert len(arrived) == 8
    listed = client.get(f"/v1/resumes/candidate/{resume.candidate_id}", headers=as_student(resume))
    assert listed.json()[0]["delete_on"] == A_YEAR.isoformat()

    assert client.get(opened.format(id=resume.id), headers=as_student(resume)).status_code == 200

    listed = client.get(f"/v1/resumes/candidate/{resume.candidate_id}", headers=as_student(resume))
    assert listed.json()[0]["delete_on"] is None
    again = late + timedelta(days=365)
    arrived, gone = live_through(client, clock, again - timedelta(days=35), again)
    assert arrived[0] == (28, again.isoformat())
    assert gone == again


def test_seeing_the_list_or_staff_looking_is_not_using_it(client, clock, resume, session):
    clock(UPLOADED + timedelta(days=300))
    client.get(f"/v1/resumes/candidate/{resume.candidate_id}", headers=as_student(resume))
    client.get(f"/v1/resumes/{resume.id}", headers=ADMIN)
    assert session.get(unused.ResumeUse, resume.id) is None


def test_uploading_it_again_is_using_it(client, clock, resume, session):
    day = UPLOADED + timedelta(days=300)
    clock(day)
    client.post(
        "/v1/resumes/from-text", json={"candidate_id": str(resume.candidate_id), "raw_text": TEXT}
    )
    assert session.get(unused.ResumeUse, resume.id).last_used_on == day


def test_no_mail_no_deletion(client, clock, resume):
    arrived, gone = live_through(
        client, clock, NEARLY, A_YEAR + timedelta(days=200), mail=lambda day: False
    )
    assert (arrived, gone) == ([], None)


def test_mail_that_comes_back_late_still_gives_four_weeks(client, clock, resume):
    back = A_YEAR + timedelta(days=60)
    arrived, gone = live_through(
        client, clock, NEARLY, back + timedelta(days=40), mail=lambda day: day >= back
    )
    assert [left for left, _ in arrived] == [28, 21, 14, 7, 6, 5, 4, 3, 2, 1]
    assert gone == back + timedelta(days=28)


def test_a_server_off_through_the_last_week_gives_the_week_again(client, clock, resume):
    back = A_YEAR + timedelta(days=20)
    arrived, gone = live_through(
        client,
        clock,
        NEARLY,
        back + timedelta(days=40),
        off=lambda day: A_YEAR - timedelta(days=10) <= day < back,
    )
    assert [left for left, _ in arrived] == [28, 21, 14, 7, 6, 5, 4, 3, 2, 1]
    assert gone == back + timedelta(days=7)


def test_a_failed_upload_goes_quietly(client, clock, resume, session):
    session.add(
        Resume(
            candidate_id=resume.candidate_id,
            raw_text="",
            filename="scan.pdf",
            parse_status="failed",
            created_at=datetime.combine(UPLOADED, datetime.min.time(), UTC),
        )
    )
    session.commit()
    clock(A_YEAR)
    found = sweep(client)
    assert found["deleted"] == 1
    assert [due["resume_id"] for due in found["reminders"]] == [str(resume.id)]


def test_one_stuck_file_does_not_keep_the_rest(client, clock, resume, session, monkeypatch):
    live_through(client, clock, NEARLY, A_YEAR - timedelta(days=1))
    clock(A_YEAR)

    def stuck(_session, _resume):
        raise OSError("disk")

    with monkeypatch.context() as patched:
        patched.setattr(router, "_delete", stuck)
        assert sweep(client) == {"deleted": 0, "failed": 1, "reminders": []}
    assert sweep(client)["deleted"] == 1


def test_only_an_admin_may_ask(client, resume):
    for path in ("/v1/resumes/unused/sweep", f"/v1/resumes/unused/{resume.id}/reminded"):
        assert client.post(path, headers=as_student(resume)).status_code == 403
        assert (
            client.post(path, headers={"X-Role": "reviewer", "X-Candidate-Id": "r"}).status_code
            == 403
        )


def test_the_students_own_delete_takes_the_record_with_it(client, clock, resume, session):
    clock(UPLOADED + timedelta(days=9))
    client.get(f"/v1/resumes/{resume.id}", headers=as_student(resume))
    assert session.get(unused.ResumeUse, resume.id) is not None
    assert client.delete(f"/v1/resumes/{resume.id}", headers=as_student(resume)).status_code == 204
    session.expire_all()
    assert session.exec(select(unused.ResumeUse)).all() == []
