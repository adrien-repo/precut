"""Print one version's section of CHANGELOG.md, for the GitHub release notes.

Usage: python .github/release_notes.py v0.1.9
"""
import re
import sys
from pathlib import Path

version = sys.argv[1].lstrip("v")
text = Path(__file__).resolve().parent.parent.joinpath("CHANGELOG.md").read_text(encoding="utf-8")
match = re.search(r"^## " + re.escape(version) + r"\b[^\n]*\n(.*?)(?=^## |\Z)", text, re.S | re.M)
print(match.group(1).strip() if match else f"See CHANGELOG.md for {version}.")
