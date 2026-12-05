"""Regressions for what the deployment clearance found (WePrepare/Deployment_Analysis).

Each test pins one finding, so the fix cannot quietly come undone:

- FINDINGS H8: one pasted token froze this module. `extract_contact` used
  unbounded patterns, quadratic on a long run with no "@": 100,000 characters
  took 183 s, holding the interpreter lock, so every other request waited too.
- FINDINGS B4: CORS allowed every origin with the identity headers, so any
  website a student had open could call this API as anyone.
"""

import time
import uuid

from backend_M01_Resume_Ingestion.claims import extract_contact
from backend_M01_Resume_Ingestion.router import RAW_TEXT_LIMIT


def test_one_long_token_is_read_in_linear_time():
    started = time.perf_counter()
    block = extract_contact("x" * RAW_TEXT_LIMIT)
    took = time.perf_counter() - started
    assert took < 2.0, f"extract_contact took {took:.1f} s on one {RAW_TEXT_LIMIT}-character token"
    assert not block.emails and not block.phones


def test_bounded_patterns_still_find_every_real_contact():
    text = (
        "Priya Sharma\n"
        "priya.s@cb.students.amrita.edu | +91 98765 43210 | 9876543210\n"
        "github.com/priyash  https://www.linkedin.com/in/priya-sharma  portfolio.dev/work\n"
    )
    block = extract_contact(text)
    assert block.emails == ["priya.s@cb.students.amrita.edu"]
    assert "+91 98765 43210" in block.phones
    assert any("github.com/priyash" in link for link in block.links)
    assert any("linkedin.com/in/priya-sharma" in link for link in block.links)
    assert any("portfolio.dev/work" in link for link in block.links)


def test_an_address_next_to_a_long_token_is_still_found():
    block = extract_contact("y" * 50_000 + " contact: a.b@example.org " + "z" * 50_000)
    assert block.emails == ["a.b@example.org"]


def test_a_paste_past_the_limit_is_refused_not_read(client):
    response = client.post(
        "/v1/resumes/from-text",
        json={"candidate_id": str(uuid.uuid4()), "raw_text": "x" * (RAW_TEXT_LIMIT + 1)},
    )
    assert response.status_code == 422


def test_a_foreign_website_gets_no_cors_grant(client):
    preflight = {
        "Access-Control-Request-Method": "GET",
        "Access-Control-Request-Headers": "x-role,x-candidate-id",
    }
    foreign = client.options("/health", headers={"Origin": "https://attacker.example", **preflight})
    assert "access-control-allow-origin" not in {k.lower() for k in foreign.headers}

    local = client.options("/health", headers={"Origin": "http://localhost:5201", **preflight})
    assert local.headers.get("access-control-allow-origin") == "http://localhost:5201"
