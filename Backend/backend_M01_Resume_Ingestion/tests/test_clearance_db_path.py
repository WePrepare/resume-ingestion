"""Regression for what the deployment clearance found (WePrepare/Deployment_Analysis FINDINGS).

The default database followed the working directory. Started from the repo
root, M01 opened a second, empty dev_m01.db there; the clearance found one left
over from August beside the real Backend/dev_m01.db. The default now sits in
Backend/ wherever the server is started from, and M01_DATABASE_URL still wins.
"""

import os
import subprocess
import sys
from pathlib import Path

from sqlalchemy.engine import make_url

BACKEND = Path(__file__).resolve().parents[2]
PRINT_URL = "import backend_M01_Resume_Ingestion.app as a; print(a.DATABASE_URL)"


def database_url(cwd: Path, **extra: str) -> str:
    env = {k: v for k, v in os.environ.items() if k != "M01_DATABASE_URL"}
    # This copy of the package, not whichever one the venv has installed.
    env["PYTHONPATH"] = os.pathsep.join([str(BACKEND), env.get("PYTHONPATH", "")])
    env.update(extra)
    out = subprocess.run(
        [sys.executable, "-c", PRINT_URL],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=True,
    )
    return out.stdout.strip().splitlines()[-1]


def opened_file(cwd: Path) -> Path:
    # A relative SQLite path is opened from the server's working directory.
    return (cwd / make_url(database_url(cwd)).database).resolve()


def test_the_default_database_is_in_backend_from_any_folder(tmp_path):
    assert opened_file(tmp_path) == BACKEND / "dev_m01.db"


def test_started_from_backend_it_is_the_same_file_as_before(tmp_path):
    # The launcher starts M01 with cwd Backend, where the old relative default
    # already pointed: no student's data moves.
    assert opened_file(BACKEND) == BACKEND / "dev_m01.db"


def test_the_environment_still_wins(tmp_path):
    chosen = f"sqlite:///{(tmp_path / 'elsewhere.db').as_posix()}"
    assert database_url(tmp_path, M01_DATABASE_URL=chosen) == chosen
