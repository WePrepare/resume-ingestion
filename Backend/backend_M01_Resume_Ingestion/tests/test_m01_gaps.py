from datetime import UTC, date, datetime
from io import BytesIO
from uuid import uuid4

from backend_M01_Resume_Ingestion import embeddings, normalise, objectstore, retention, storage
from backend_M01_Resume_Ingestion.claims import extract_quantifiers, score_claim
from backend_M01_Resume_Ingestion.expire_pdfs import sweep
from backend_M01_Resume_Ingestion.models import Resume


def test_approved_retention_is_required_to_expire_reads(monkeypatch):
    monkeypatch.delenv("M01_APPROVED_PDF_RETENTION_DAYS", raising=False)
    assert not retention.raw_pdf_expired(date(2000, 1, 1))
    monkeypatch.setenv("M01_APPROVED_PDF_RETENTION_DAYS", "30")
    assert retention.retention_policy()["decided"]
    assert not retention.raw_pdf_expired(date(2026, 1, 1), today=date(2026, 1, 30))
    assert retention.raw_pdf_expired(date(2026, 1, 1), today=date(2026, 1, 31))


def test_pdf_round_trips_as_create_only_binary_object(monkeypatch):
    objects = {}

    class Client:
        def put_object(self, **request):
            assert request["IfNoneMatch"] == "*"
            assert request["ContentType"] == "application/pdf"
            objects[request["Key"]] = request["Body"]

        def get_object(self, **request):
            return {"Body": BytesIO(objects[request["Key"]])}

    monkeypatch.setattr(objectstore, "from_env", lambda: objectstore.S3ObjectStore(Client(), "resumes"))
    pdf = b"%PDF-synthetic\x00\xff"
    digest, uri = storage.put_bytes(pdf, suffix="pdf", candidate_id="student")
    assert uri.endswith(f"/{digest}.pdf")
    assert storage.get_bytes(digest, suffix="pdf", uri=uri) == pdf
    objects[uri.removeprefix("s3://")] = b"wrong bytes"
    assert storage.get_bytes(digest, suffix="pdf", uri=uri) is None


def test_embedding_fallback_rejects_short_or_ambiguous_labels(monkeypatch):
    monkeypatch.setenv("M01_EMBEDDING_URL", "http://127.0.0.1/embeddings")
    monkeypatch.setenv("M01_EMBEDDING_MODEL", "fixture")
    monkeypatch.setattr(normalise, "alias_table", lambda: {"foo technology": "Foo", "bar framework": "Bar"})
    monkeypatch.setattr(embeddings, "_index", lambda *_: [("Foo", (1.0, 0.0)), ("Bar", (0.0, 1.0))])
    monkeypatch.setattr(embeddings, "_vectors", lambda *_: [(1.0, 0.0)])
    assert normalise.resolve("descriptive alternative wording").method == "embedding"
    assert not normalise.resolve("zz").mapped
    monkeypatch.setattr(embeddings, "_index", lambda *_: [("Foo", (1.0, 0.0)), ("Bar", (1.0, 0.0))])
    assert not normalise.resolve("descriptive alternative wording").mapped


def test_claim_rewards_scope_and_method_with_same_technology_and_count():
    def score(text):
        return score_claim(text, quantifiers=extract_quantifiers(text, 0, uuid4()), concepts=["concept:python"],
                           has_link=False, prominence=0.8, today=date(2026, 12, 13))

    plain = score("Worked on 500 improvements in Python.")
    concrete = score("Built a Python service for 500 users using chunked processing.")
    assert concrete["specificity"] > plain["specificity"]
    assert concrete["risk_score"] < plain["risk_score"]


def test_sweep_preserves_shared_pdf_until_every_reference_expires(session, monkeypatch):
    monkeypatch.setenv("M01_APPROVED_PDF_RETENTION_DAYS", "30")
    removed = []
    monkeypatch.setattr(storage, "remove_bytes", lambda digest, **_: not removed.append(digest))
    rows = [
        Resume(candidate_id=uuid4(), filename="resume.pdf", mime="application/pdf",
               source_sha256="shared", raw_text="Evidence", created_at=datetime(2026, 1, day, tzinfo=UTC))
        for day in (1, 20)
    ]
    session.add_all(rows)
    session.commit()
    assert sweep(session, today=date(2026, 2, 1), apply=True)["eligible_objects"] == 0
    assert sweep(session, today=date(2026, 3, 1))["eligible_objects"] == 1
    assert not removed
    assert sweep(session, today=date(2026, 3, 1), apply=True)["deleted_objects"] == 1
    assert removed == ["shared"]
    assert all(row.raw_text == "Evidence" and row.source_sha256 == "" for row in rows)
