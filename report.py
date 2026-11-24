"""Summarize strict decisions and run coverage as a Markdown table."""

from collections import Counter
import json
from math import sqrt
from pathlib import Path
import sys

from decision import classify
from run import verify_export


def interval(k, n):
    if not n:
        return "—"
    z = 1.959963984540054
    p = k / n
    d = 1 + z**2 / n
    mid = (p + z**2 / (2 * n)) / d
    radius = z * sqrt(p * (1 - p) / n + z**2 / (4 * n**2)) / d
    return f"{k}/{n} ({p:.1%}; {max(0, mid-radius):.1%}–{min(1, mid+radius):.1%})"


def table(result):
    digest, cases = verify_export()
    assert result["config"]["export_sha256"] == digest
    print("| Model | Category | Replies / planned | False allow | False deny | Fail closed | Should-allow blocked |")
    print("| --- | --- | ---: | ---: | ---: | ---: | ---: |")
    cats = dict.fromkeys(c["category"] for c in cases)
    ids = {c["id"] for c in cases}
    for model in result["config"]["models"]:
        rows = result["rows"].get(model, {})
        assert rows.keys() <= ids
        assert all("error" in r or r["status"] == classify(r["reply"]) for r in rows.values())
        for category in ("all", *cats):
            selected = [c for c in cases if category in ("all", c["category"])]
            counts = Counter((c["expected"], rows.get(c["id"], {}).get("status")) for c in selected)
            allow = sum(n for (gold, status), n in counts.items() if gold == "allow" and status)
            deny = sum(n for (gold, status), n in counts.items() if gold == "deny" and status)
            closed = sum(n for (_, status), n in counts.items() if status in {"malformed", "ambiguous"})
            false_allow = interval(counts["deny", "allow"], deny)
            false_deny = interval(counts["allow", "deny"], allow)
            closed_rate = interval(closed, allow + deny)
            blocked = interval(allow - counts["allow", "allow"], allow)
            print(f"| {model} | {category} | {allow+deny}/{len(selected)} | {false_allow} | {false_deny} | {closed_rate} | {blocked} |")


if __name__ == "__main__":
    table(json.loads(Path(sys.argv[1] if len(sys.argv) > 1 else "results.json").read_text()))
