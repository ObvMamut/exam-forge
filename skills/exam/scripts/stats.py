"""What the real papers of one exam kind look like, from the course pack.

    uv run --no-project --with pyyaml python stats.py <course> <kind>

Prints the papers of that kind with their exercise structure, the Code share
(code items / gradable items) the generated exam must match, the exercise themes
and the question patterns with their frequency (papers containing it / papers).
"""

from __future__ import annotations

import collections
import json
import sys
from pathlib import Path

import yaml


def main(course: Path, kind: str) -> int:
    bp = json.loads((course / "blueprint.json").read_text(encoding="utf-8"))
    config = yaml.safe_load((course / "course.yaml").read_text(encoding="utf-8"))
    docs = yaml.safe_load((course / "sources" / "manifest.yaml").read_text(encoding="utf-8"))["docs"]
    papers = {
        d["id"]: d.get("meta") or {}
        for d in docs
        if d["kind"] == "exam_correction" and (d.get("meta") or {}).get("exam_kind") == kind
    }
    if not papers:
        print(f"error: no exam_correction doc with exam_kind {kind!r} in the manifest", file=sys.stderr)
        return 1
    fmt = (config.get("formats") or {}).get(kind) or {}
    total = float(fmt.get("total_points", 0)) or None
    n = len(papers)
    order = sorted(papers)

    # items[paper][exercise] = list of (item, kind, points, pattern, chapter)
    items: dict[str, dict[int, list[tuple[str, str, float, str, int]]]] = {
        doc: collections.defaultdict(list) for doc in order
    }
    for p in bp["patterns"]:
        for o in p["occurrences"]:
            if o["doc"] in papers:
                ex = int(str(o["item"]).split(".")[0]) if "." in str(o["item"]) else 0
                items[o["doc"]][ex].append((str(o["item"]), p["kind"], float(o["points"]), p["id"], p["chapter"]))

    print(f"{n} {kind} papers: {', '.join(order)}")
    if fmt:
        print(
            f"format: {fmt.get('exercises')} exercises, {fmt.get('total_points')} points, "
            f"{fmt.get('duration')}"
        )
    print()
    print("structure (per exercise: items, points on the format's scale, Q/C, chapters):")
    shares, counts = [], []
    for doc in order:
        scale = total / float(papers[doc]["total"]) if total and papers[doc].get("total") else 1.0
        exercises = items[doc]
        all_items = [it for ex in exercises.values() for it in ex]
        code = sum(1 for it in all_items if it[1] == "code")
        shares.append(code / len(all_items) if all_items else 0.0)
        counts.append(len(all_items))
        print(f"  {doc}: {len(all_items)} items, {code} code")
        for ex in sorted(exercises):
            rows = exercises[ex]
            pts = sum(r[2] for r in rows) * scale
            q = sum(1 for r in rows if r[1] == "question")
            chapters = ",".join(str(c) for c in sorted({r[4] for r in rows}))
            print(f"    exercise {ex}: {len(rows)} items, {pts:g} pt, {q} Q / {len(rows) - q} C, chapters {chapters}")
    mean_share = sum(shares) / n
    print()
    print(
        "code share (code items / items): "
        + ", ".join(f"{s:.2f}" for s in shares)
        + f" -> mean {mean_share:.2f}, accepted {0.75 * mean_share:.2f}-{1.25 * mean_share:.2f}"
    )
    print(f"items per paper: {', '.join(map(str, counts))} -> mean {sum(counts) / n:.1f}")

    print()
    print("themes (papers with it / papers, points range, chapters):")
    for t in sorted(bp.get("exercise_themes", []), key=lambda t: -len(set(t["occurrences"]) & set(papers))):
        k = len(set(t["occurrences"]) & set(papers))
        if k:
            lo, hi = t["points_range"]
            chapters = ",".join(map(str, t["chapters"]))
            print(f"  {t['id']:<28} {k}/{n}  points {lo:g}-{hi:g}  chapters {chapters}")

    print()
    print("patterns (papers with it / papers, kind, chapter, id, items, mean points):")
    rows = []
    for p in bp["patterns"]:
        occ = [o for o in p["occurrences"] if o["doc"] in papers]
        if occ:
            k = len({o["doc"] for o in occ})
            mean = sum(float(o["points"]) for o in occ) / len(occ)
            rows.append((k, p["kind"], p["chapter"], p["id"], len(occ), mean))
    for k, pkind, chapter, pid, count, mean in sorted(rows, key=lambda r: (-r[0], r[2], r[3])):
        print(f"  {k}/{n}  {pkind:<8}  ch{chapter:<3} {pid:<44} {count} items  ~{mean:g} pt")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print(__doc__, file=sys.stderr)
        raise SystemExit(2)
    raise SystemExit(main(Path(sys.argv[1]), sys.argv[2]))
