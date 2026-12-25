"""A student's resume goes out on their own Groq key, and with STUDENT_KEYS=required on no other.

No socket: the request is caught where it would leave.
"""

from __future__ import annotations

import io
import json
import time
import urllib.error

import pytest
from ai_core import student_keys
from backend_M01_Resume_Ingestion import llm as llm_module
from backend_M01_Resume_Ingestion import probes
from backend_M01_Resume_Ingestion.app import app
from backend_M01_Resume_Ingestion.llm import JOB_PROBES, get_llm, set_llm
from backend_M01_Resume_Ingestion.tests.test_llm import _claim

SAVED = {"asha": "gsk_asha", "ben": "gsk_ben"}


class _Answer(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


@pytest.fixture
def sent(monkeypatch):
    """Every key that would have reached Groq."""
    keys: list[str] = []

    def urlopen(request, timeout):
        keys.append(request.get_header("Authorization").removeprefix("Bearer "))
        return _Answer(json.dumps({"choices": [{"message": {"content": '{"a": 1}'}}]}).encode())

    monkeypatch.setenv("GROQ_API_KEY", "gsk_platform")
    monkeypatch.delenv("GROQ_API_KEYS", raising=False)
    monkeypatch.delenv("STUDENT_KEYS", raising=False)
    monkeypatch.setattr(llm_module.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(
        student_keys,
        "_fetch",
        lambda who: student_keys.Lookup(
            key=SAVED.get(who), reason="" if who in SAVED else "none_saved"
        ),
    )
    student_keys.forget()
    set_llm(None)
    yield keys
    student_keys.forget()
    set_llm(None)


def ask(who):
    with student_keys.acting_for(who):
        return get_llm().structured(job=JOB_PROBES, system="s", user="u", schema={"type": "object"})


def test_each_student_pays_with_their_own_key_and_never_anothers(sent):
    assert ask("asha").ok and ask("ben").ok and ask("asha").ok
    assert sent == ["gsk_asha", "gsk_ben", "gsk_asha"]


def test_without_a_saved_key_the_platforms_is_used_until_keys_are_required(sent, monkeypatch):
    assert ask("cara").ok and sent == ["gsk_platform"]
    monkeypatch.setenv("STUDENT_KEYS", "required")
    refused = ask("cara")
    assert not refused.ok and "has not added a groq key" in refused.reason
    assert sent == ["gsk_platform"]


def test_a_keyless_student_asking_first_does_not_switch_the_model_off_for_the_rest(sent, monkeypatch):
    monkeypatch.setenv("STUDENT_KEYS", "required")
    assert not ask("cara").ok
    assert ask("asha").ok and sent == ["gsk_asha"]


def test_a_used_up_day_is_noted_and_not_tried_again(sent, monkeypatch):
    noted = []
    monkeypatch.setattr(student_keys, "_post_note", lambda who, kind: noted.append((who, kind)))
    tries = []

    def refuse(request, timeout):
        tries.append(1)
        raise urllib.error.HTTPError("u", 429, "no", {}, io.BytesIO(b"limit reached: requests per day (RPD)"))

    monkeypatch.setattr(llm_module.urllib.request, "urlopen", refuse)
    assert not ask("asha").ok
    assert len(tries) == 1
    for _ in range(100):
        if noted:
            break
        time.sleep(0.01)
    assert noted == [("asha", "day_limit")]


def test_the_app_knows_whose_request_it_is(sent):
    """The middleware is on the app itself: a student's request acts for that student."""
    assert any(m.cls is student_keys.ActingStudentMiddleware for m in app.user_middleware)


def test_questions_written_side_by_side_stay_on_the_students_key(sent):
    """`probes.enrich` works in a pool of threads, and a thread does not know whose work it does."""
    claims = [_claim(f"Built service {n} in Python for 200 users") for n in range(6)]
    with student_keys.acting_for("asha"):
        probes.enrich(claims, concepts_by_label={})
    assert len(sent) == 6 and set(sent) == {"gsk_asha"}
