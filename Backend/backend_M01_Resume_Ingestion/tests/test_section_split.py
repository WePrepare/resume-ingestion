"""Sections on a typeset resume — the 21 Dec live run, row 48.

A one-page resume with six headings came back as ten sections: "SKILLS" alone,
then "Languages:", "Frameworks:" and "Tools:" each as a Skills section of their
own, and a bold four-word project title starting an `unknown` section in the
middle of PROJECTS (longer titles did not, only by their word count).
"""

from __future__ import annotations

import uuid

import pytest
from backend_M01_Resume_Ingestion import claims, documents

fitz = pytest.importorskip("fitz")


def _resume_pdf() -> bytes:
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    y = 50

    def line(text: str, size: float = 10, bold: bool = False) -> None:
        nonlocal y
        page.insert_text((50, y), text, fontsize=size, fontname="hebo" if bold else "helv")
        y += size + 5

    line("Asha Verma", 18, True)
    line("asha@example.com | Coimbatore", 9)
    line("EDUCATION", 11, True)
    line("B.Tech Computer Science and Engineering, 2022-2026, CGPA 8.4")
    line("SKILLS", 11, True)
    line("Languages: Python, Java, SQL")
    line("Frameworks: React, FastAPI, PyTorch")
    line("Tools: Git, Docker, Redis")
    line("PROJECTS", 11, True)
    line("Campus Canteen Ordering App (React, Node.js, PostgreSQL)", 10, True)
    line("- Built a pre-order web app used by 600 students.")
    line("Traffic Sign Classifier (PyTorch)", 10, True)
    line("- Trained a CNN on GTSRB; 97.2% test accuracy.")
    line("EXPERIENCE", 11, True)
    line("Software Engineering Intern, Brightline Labs (May-Jul 2025)", 10, True)
    line("- Wrote REST endpoints in FastAPI.")
    data = doc.tobytes()
    doc.close()
    return data


def _kinds() -> list[str]:
    document = documents.parse(_resume_pdf(), "resume.pdf")
    sections = claims.segment(
        document.text,
        uuid.uuid4(),
        geometry=document,
        confidence_penalty=document.confidence_penalty,
    )
    return [section.kind for section in sections]


def test_one_section_per_heading():
    assert _kinds() == ["contact", "education", "skills", "projects", "experience"]


def test_a_label_line_inside_skills_stays_in_skills():
    assert _kinds().count("skills") == 1


def test_a_short_bold_project_title_does_not_split_projects():
    assert "unknown" not in _kinds()
