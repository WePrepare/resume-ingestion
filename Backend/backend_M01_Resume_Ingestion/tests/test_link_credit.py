"""A link in a bullet counts, though the app only ever works on the masked copy (2026-12-25).

`redact` masks every link with the contact block, and scoring ran on the masked text: "code at
github.com/…" scored exactly like a line with nothing behind it. The unit tests passed because
they scored unmasked text, so these go through the upload.
"""

import uuid

LINE = "Built a route planner in Python, code at github.com/priyash/routes with 40 users"
RESUME = f"""PRIYA SHARMA
priya.sharma@example.com | +91 98765 43210

PROJECTS
- {LINE}
- Built a parcel tracker in Python, details sent by priya.sharma@example.com to 40 users
"""


def _ingest(client):
    res = client.post(
        "/v1/resumes/ingest", json={"candidate_id": str(uuid.uuid4()), "raw_text": RESUME}
    )
    assert res.status_code == 201, res.text
    return res.json()


def test_a_link_makes_a_claim_easier_to_check_and_stays_masked(client):
    linked, plain = _ingest(client)["claims"]
    assert linked["verifiability"] - plain["verifiability"] == 0.5
    assert "github.com" not in linked["text"]


def test_an_email_address_is_not_a_link(client):
    _, plain = _ingest(client)["claims"]
    assert plain["verifiability"] == 0.35  # the floor and the number, nothing for "example.com"


def test_editing_the_line_keeps_the_credit_while_the_link_is_on_it(client):
    body = _ingest(client)
    claim = body["claims"][0]
    url = f"/v1/resumes/{body['id']}/claims/{claim['id']}"

    kept = claim["text"].replace("40 users", "45 users")
    res = client.patch(url, json={"field": "text", "value": kept})
    assert res.json()["claims"][0]["verifiability"] == claim["verifiability"]

    dropped = "Built a route planner in Python with 45 users"
    res = client.patch(url, json={"field": "text", "value": dropped})
    assert res.json()["claims"][0]["verifiability"] == 0.35


def test_a_header_with_an_email_and_a_phone_reads_as_contact(client):
    contact = next(s for s in _ingest(client)["sections"] if s["kind"] == "contact")
    assert contact["confidence"] >= 0.9
