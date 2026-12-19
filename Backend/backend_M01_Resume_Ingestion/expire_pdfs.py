"""Operator job for approved PDF expiry. Dry run unless --apply is supplied."""

from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import UTC, date, datetime

from sqlmodel import Session, select

from backend_M01_Resume_Ingestion import objectstore, retention, storage
from backend_M01_Resume_Ingestion.models import Resume


def sweep(session: Session, *, today: date, apply: bool = False) -> dict[str, int]:
    days = retention.approved_days()
    if days is None:
        raise ValueError("Set M01_APPROVED_PDF_RETENTION_DAYS after policy approval.")
    groups: dict[tuple[str, str], list[Resume]] = defaultdict(list)
    for row in session.exec(select(Resume).where(Resume.mime == "application/pdf", Resume.source_sha256 != "")):
        if row.source_uri.startswith("s3://"):
            groups[("remote", row.source_uri.removeprefix("s3://"))].append(row)
        else:
            groups[("local", row.source_sha256)].append(row)
    report = {"eligible_objects": 0, "deleted_objects": 0, "failed_objects": 0}
    for (location, key), rows in groups.items():
        if not all(retention.is_expired(row.created_at.date(), today=today, days=days) for row in rows):
            continue
        report["eligible_objects"] += 1
        if not apply:
            continue
        if location == "remote":
            remote = objectstore.from_env()
            removed = remote is not None and remote.delete(key)
        else:
            removed = storage.remove_bytes(key, suffix="pdf", missing_ok=True)
        if not removed:
            report["failed_objects"] += 1
            continue
        for row in rows:
            row.source_uri = ""
            row.source_sha256 = ""
            session.add(row)
        session.commit()
        report["deleted_objects"] += 1
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Delete eligible originals while upload writers are stopped.")
    args = parser.parse_args()
    from backend_M01_Resume_Ingestion.app import engine

    with Session(engine) as session:
        try:
            result = sweep(session, today=datetime.now(UTC).date(), apply=args.apply)
        except ValueError as exc:
            parser.error(str(exc))
    print(result)
    return int(bool(result["failed_objects"]))


if __name__ == "__main__":
    raise SystemExit(main())
