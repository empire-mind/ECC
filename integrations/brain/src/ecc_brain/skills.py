"""Find the few ECC skills that fit a task, so the model never has to read about all of them."""

import math
import re
from collections import Counter
from pathlib import Path

import yaml

_NAME = re.compile(r"[a-z0-9][a-z0-9-]*")
_COMMON = frozenset(
    "a an and any are as at be by can do for from has have how in into is it its of on or our "
    "should so that the their them this to use used user using we when with work you your "
    "add change check code fix make new need project skill task too write".split()
)


def _words(text: str) -> list[str]:
    words = re.findall(r"[a-z0-9+#]+", text.lower())
    return [re.sub(r"(?<=\w{3})(ing|es|ed|s)$", "", w) for w in words if w not in _COMMON]


def _describe(folder: Path) -> str | None:
    try:
        text = (folder / "SKILL.md").read_text()
        front = yaml.safe_load(text.split("---", 2)[1])
        return str(front["description"])
    except (OSError, IndexError, KeyError, TypeError, ValueError, yaml.YAMLError):
        return None


def pick_skills(task: str, root: Path, limit: int = 3) -> list[str]:
    """Rank skills by BM25 on name and description. A match on the name counts three times."""
    pages: dict[str, Counter[str]] = {}
    for folder in sorted(root.iterdir()):
        if _NAME.fullmatch(folder.name) and (about := _describe(folder)):
            pages[folder.name] = Counter(_words(folder.name) * 3 + _words(about))
    if not pages:
        return []
    usual = sum(p.total() for p in pages.values()) / len(pages)
    seen_in = Counter(word for page in pages.values() for word in page)

    def score(page: Counter[str]) -> float:
        total = 0.0
        for word in set(_words(task)):
            if count := page[word]:
                rare = math.log(1 + (len(pages) - seen_in[word] + 0.5) / (seen_in[word] + 0.5))
                total += rare * count * 2.2 / (count + 0.3 + 0.9 * page.total() / usual)
        return total

    ranked = sorted(pages, key=lambda name: (-score(pages[name]), name))
    return [name for name in ranked[:limit] if score(pages[name]) > 0]
