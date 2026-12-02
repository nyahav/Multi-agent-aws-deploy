"""Loading and validating the golden question set."""

import json
from pathlib import Path
from typing import List

CATEGORIES = ("in_kb", "not_in_kb", "off_topic")


def validate_golden_set(items: List[dict]) -> None:
    """Raise ValueError if the set is malformed. Checked before every evaluation run."""
    seen = set()
    for index, item in enumerate(items, start=1):
        where = f"entry {index} ({item.get('id', '?')})"
        for key in ("id", "category", "question"):
            if not item.get(key):
                raise ValueError(f"{where}: missing '{key}'")
        if item["id"] in seen:
            raise ValueError(f"{where}: duplicate id")
        seen.add(item["id"])
        if item["category"] not in CATEGORIES:
            raise ValueError(f"{where}: category must be one of {CATEGORIES}")
        if item["category"] == "in_kb" and not item.get("expected_source"):
            raise ValueError(f"{where}: in_kb entries need 'expected_source'")
        if item["category"] != "in_kb" and item.get("expected_source") is not None:
            raise ValueError(f"{where}: only in_kb entries may set 'expected_source'")


def load_golden_set(path: Path) -> List[dict]:
    items = []
    with open(path, encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            try:
                items.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{line_number}: invalid JSON ({exc})") from exc
    validate_golden_set(items)
    return items
