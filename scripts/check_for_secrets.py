from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
IGNORE_DIRS = {
    ".git",
    ".venv",
    ".terraform",
    ".pytest_cache",
    "__pycache__",
    "node_modules",
    "dist",
    "build",
}

PATTERNS = [
    (re.compile(r"\b(?:AKIA|ASIA|ABIA|ACCA|A3T[A-Z0-9])[A-Z0-9]{16}\b"), "AWS access key ID"),
    (re.compile(r"aws_secret_access_key\s*=\s*(?!.*(?:your-|replace-me|example|placeholder|dummy|changeme|<))(?P<value>[^\r\n#\s]+)"), "AWS secret access key"),
    (re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH )?PRIVATE KEY-----"), "private key"),
]


def is_ignored(path: Path) -> bool:
    return any(part in IGNORE_DIRS for part in path.parts)


def scan_file(path: Path) -> list[str]:
    try:
        text = path.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        return []

    findings: list[str] = []
    for pattern, label in PATTERNS:
        for match in pattern.finditer(text):
            value = match.group(0)
            if label == "AWS secret access key":
                value = match.group("value")
            findings.append(f"{label}: {value[:40]}")
    return findings


def main() -> int:
    issues: list[str] = []

    for path in sorted(ROOT.rglob("*")):
        if not path.is_file():
            continue
        if is_ignored(path):
            continue

        ext = path.suffix.lower()
        if ext in {".png", ".jpg", ".jpeg", ".gif", ".svg", ".ico", ".pdf", ".zip", ".pyc"}:
            continue

        findings = scan_file(path)
        if findings:
            rel = path.relative_to(ROOT)
            issues.append(f"{rel}: " + "; ".join(findings))

    if issues:
        print("Possible secrets or credential material detected:")
        for issue in issues:
            print(f" - {issue}")
        return 1

    print("No suspicious credential patterns detected.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
