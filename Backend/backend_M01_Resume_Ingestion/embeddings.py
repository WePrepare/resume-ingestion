"""Optional OpenAI-compatible embeddings for curated skill labels."""

from __future__ import annotations

import functools
import math
import os
import time
from urllib.parse import urlsplit

import httpx

THRESHOLD = 0.86
MIN_MARGIN = 0.02
BATCH_SIZE = 64
_retry_after: dict[tuple[str, str], float] = {}


def _vectors(url: str, model: str, token: str, labels: list[str]) -> list[tuple[float, ...]]:
    result = httpx.post(
        url,
        headers={"Authorization": f"Bearer {token}"} if token else {},
        json={"model": model, "input": labels},
        timeout=3.0,
    )
    result.raise_for_status()
    rows = sorted(result.json()["data"], key=lambda row: row["index"])
    if [row["index"] for row in rows] != list(range(len(labels))):
        raise ValueError("Embedding response does not match input")
    vectors = []
    for row in rows:
        vector = tuple(float(value) for value in row["embedding"])
        norm = math.hypot(*vector)
        if not norm or not math.isfinite(norm):
            raise ValueError("Embedding vector is invalid")
        vectors.append(tuple(value / norm for value in vector))
    return vectors


@functools.lru_cache(maxsize=2)
def _index(settings: tuple[str, str, str], aliases: tuple[tuple[str, str], ...]):
    indexed = []
    for start in range(0, len(aliases), BATCH_SIZE):
        batch = aliases[start:start + BATCH_SIZE]
        vectors = _vectors(*settings, [label for label, _ in batch])
        indexed.extend((canonical, vector) for (_, canonical), vector in zip(batch, vectors, strict=True))
    return indexed


def nearest(label: str, aliases: dict[str, str]) -> str | None:
    url = os.environ.get("M01_EMBEDDING_URL", "")
    model = os.environ.get("M01_EMBEDDING_MODEL", "")
    if not url or not model or len(label) > 120:
        return None
    service = (url, model)
    if time.monotonic() < _retry_after.get(service, 0):
        return None
    try:
        endpoint = urlsplit(url)
        if not endpoint.hostname or endpoint.username or endpoint.password or (
            endpoint.scheme != "https"
            and (endpoint.scheme != "http" or endpoint.hostname not in {"localhost", "127.0.0.1", "::1"})
        ):
            return None
        settings = (url, model, os.environ.get("M01_EMBEDDING_API_KEY", ""))
        indexed = _index(settings, tuple(sorted(aliases.items())))
        query = _vectors(*settings, [label])[0]
        scores: dict[str, float] = {}
        for canonical, vector in indexed:
            if len(vector) != len(query):
                return None
            similarity = math.fsum(a * b for a, b in zip(vector, query, strict=True))
            scores[canonical] = max(similarity, scores.get(canonical, -1.0))
        ranked = sorted(scores.items(), key=lambda pair: -pair[1])
        if ranked and ranked[0][1] >= THRESHOLD and (
            len(ranked) == 1 or ranked[0][1] - ranked[1][1] >= MIN_MARGIN
        ):
            return ranked[0][0]
    except (httpx.HTTPError, ValueError, TypeError, KeyError):
        _retry_after[service] = time.monotonic() + 30
        return None
    return None
