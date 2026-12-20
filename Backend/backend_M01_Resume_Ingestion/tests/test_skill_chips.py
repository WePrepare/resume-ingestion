"""What a student sees as skill chips on a real resume (20 Dec live run, row 8): names of skills, not the prose
and link labels around them."""
from backend_M01_Resume_Ingestion.extract import extract_surface_forms

RESUME = """Asha Rao
asha@example.com | +91 98765 43210 | [GitHub] | [LinkedIn]
TECHNICAL SKILLS
Programming: Python, C++, SQL
Frameworks: React, FastAPI
Machine Learning, Deep Learning
ACHIEVEMENTS & CERTIFICATIONS
Presented DRISHTI at ICTIS 2026
Built a classifier (98.4% precision)
PROJECTS
Chatbot - Python, Docker
"""


def test_the_list_stops_at_a_heading_with_an_ampersand():
    forms = extract_surface_forms(RESUME)
    assert forms == ["Python", "C++", "SQL", "React", "FastAPI", "Machine Learning", "Deep Learning"]


def test_deep_learning_is_kept_whole():
    assert "Deep Learning" in extract_surface_forms("SKILLS\nDeep Learning, Computer Vision")


def test_deep_knowledge_of_is_still_a_run_up():
    assert extract_surface_forms("Required: deep knowledge of Python") == ["Python"]


def test_a_link_label_in_brackets_is_not_a_skill_in_brackets():
    assert extract_surface_forms("SKILLS\n[GitHub], Git") == ["GitHub", "Git"]


def test_a_stop_word_left_by_a_split_is_not_a_skill():
    assert extract_surface_forms("SKILLS\nat, Python") == ["Python"]


def test_a_measurement_or_half_a_parenthesis_is_not_a_skill():
    assert extract_surface_forms("SKILLS\n98.4% precision), Python") == ["Python"]
