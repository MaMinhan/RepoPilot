"""Rank versioned upstream documentation paths for both search routes."""

import re
from pathlib import PurePosixPath


def rank_paths(tree: list[str], terms: list[str]) -> list[str]:
    tokens = set(re.findall(r"[a-z0-9]+", " ".join(terms).lower()))
    ranked = []
    for path in tree:
        file = PurePosixPath(path)
        if file.stem.lower() in {"code_of_conduct", "contributing", "license"}:
            continue
        if file.suffix.lower() not in {".rst", ".md", ".mdx", ".txt"}:
            continue
        if not any(part.lower() in {"doc", "docs", "documentation"} for part in file.parts[:-1]) and file.stem.lower() != "readme":
            continue
        words = set(re.findall(r"[a-z0-9]+", file.stem.lower()))
        score = len(words & tokens) if not any(part.lower() in {"whatsnew", "changelog"} for part in file.parts) else 0
        if score:
            ranked.append((score, path))
    return [path for _, path in sorted(ranked, key=lambda item: (-item[0], len(item[1]), item[1]))[:12]]
