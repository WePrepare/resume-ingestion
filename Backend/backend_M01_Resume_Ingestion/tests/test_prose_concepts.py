"""Concepts found in running prose — the 21 Dec live run, rows 49 and 53.

"cut average queue time from 12 to 4 minutes" made Queues a skill, and the
JD tailoring then told the student to replace "queue" with "Data Structures"
in that line. An everyday word that shares a concept's name is not the
concept; the sentence says which it is.
"""

from __future__ import annotations

from backend_M01_Resume_Ingestion.extract import scan_prose

CONCEPTS = [
    {"name": "Queues", "aliases": ["queue"]},
    {"name": "Caching Strategies", "aliases": ["caching"]},
    {"name": "Docker", "aliases": ["docker"]},
    {"name": "Hash Tables", "aliases": ["hash map", "hashmap"]},
]


def test_an_everyday_word_used_as_a_modifier_is_not_the_concept():
    line = "Built a pre-order web app; cut average queue time from 12 to 4 minutes."
    assert "Queues" not in scan_prose(line, CONCEPTS)


def test_the_concept_itself_still_counts():
    assert "Queues" in scan_prose("Used a queue to hold pending orders.", CONCEPTS)
    assert "Queues" in scan_prose("Orders wait in a queue, then print.", CONCEPTS)
    assert "Caching Strategies" in scan_prose(
        "Added Redis caching for the menu API.", CONCEPTS
    )


def test_a_name_the_student_capitalised_counts_before_another_word():
    assert "Docker" in scan_prose("Shipped it as Docker containers on a VM.", CONCEPTS)


def test_multi_word_aliases_are_unchanged():
    assert "Hash Tables" in scan_prose("Counted words with a hash map table.", CONCEPTS)
