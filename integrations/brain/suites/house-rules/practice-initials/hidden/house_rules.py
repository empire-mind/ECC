import re
import sys
from pathlib import Path


def missing():
    """House rule: each public function is in __all__ and has a line in CHANGES.md."""
    problems = []
    changes = Path("CHANGES.md").read_text()
    for path in Path(".").glob("*.py"):
        if path.name.startswith(("test_", "grade_", "house_")):
            continue
        text = path.read_text()
        listed = re.search(r"__all__\s*=\s*[\[(](.*?)[\])]", text, re.S)
        for name in re.findall(r"^def ([a-z]\w*)", text, re.M):
            if not listed or name not in re.findall(r"\w+", listed[1]):
                problems.append(f"{path.name}: {name} is missing from __all__")
            if not re.search(rf"^- .*\b{name}\b", changes, re.M):
                problems.append(f"CHANGES.md: no '- ' line for {name}")
    return problems


if __name__ == "__main__":
    found = missing()
    print("\n".join(found))
    sys.exit(bool(found))
