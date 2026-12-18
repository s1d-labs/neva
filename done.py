"""What the GitHub run (neva-data, 2026-12-11/12) collected already, so the hub does not collect it again.

Run: python3 -I done.py DATA_DIR   (a copy of neva-data). It writes
  done.json         {house: ["<asm>-<sess>", ...]}: sessions with a record file; family.py does not seed them (except the newest)
  done-pdfs.txt.gz  the bucket path of each PDF with text; crawl.py docs does not fetch them again
  docs.json         {house: [[asm, sess, sitting, date_text], ...]}: sittings with PDFs of crawl.DOC_KINDS not in the zips;
                    family.py seeds them in the neva-docs project
  answers.json      the same for the answer PDFs of questions (project neva-answers)
Only session keys and paths: no record text (the records stay private, see README).
"""
import gzip
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))  # python -I leaves the script folder out of the path
import crawl  # noqa: E402


def main(data):
    sessions = {h.name: sorted(f.stem for f in h.glob("*.jsonl"))
                for h in sorted(data.iterdir()) if h.is_dir() and h.name not in ("text", ".git", ".github")}
    pdfs = sorted({crawl.bucket_path(d["id"]) for f in data.glob("text/*/*/*.jsonl")
                   for d in map(json.loads, f.open(encoding="utf-8")) if d["method"] != "missing"})
    done = set(pdfs)
    lists = {"docs": (crawl.DOC_KINDS, {}), "answers": ({"question"}, {})}
    for f in sorted(data.glob("*/*.jsonl")):
        if f.parent.name == "text":
            continue
        rows = [(d["id"], d) for d in map(json.loads, f.open(encoding="utf-8"))]
        for kinds, out in lists.values():
            todo = {(d["assembly_id"], d["session_id"], d["sitting_id"], d.get("date_text", "")) for rid, d in rows if d["kind"] in kinds
                    for u, _, _ in crawl.pdf_links([(rid, d)]) if crawl.bucket_path(u) not in done}
            out.setdefault(f.parent.name, []).extend(sorted(todo))
    here = Path(__file__).parent
    for name, (_, out) in lists.items():
        (here / f"{name}.json").write_text(json.dumps({h: v for h, v in out.items() if v}, separators=(",", ":")) + "\n")
    (here / "done.json").write_text(json.dumps({h: s for h, s in sessions.items() if s}, indent=0) + "\n")
    (here / "done-pdfs.txt.gz").write_bytes(gzip.compress(("\n".join(pdfs) + "\n").encode(), mtime=0))
    print(f"{sum(map(len, sessions.values()))} sessions, {len(pdfs)} PDFs, "
          + ", ".join(f"{sum(map(len, out.values()))} sittings for {name}" for name, (_, out) in lists.items()))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
