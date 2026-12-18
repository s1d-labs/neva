"""What the GitHub run (neva-data, 2026-12-11/12) collected already, so the hub does not collect it again.

Run: python3 -I done.py DATA_DIR   (a copy of neva-data). It writes
  done.json         {house: ["<asm>-<sess>", ...]}: sessions with a record file; family.py does not seed them (except the newest)
  done-pdfs.txt.gz  the bucket path of each PDF with text; crawl.py docs does not fetch them again
  docs.json         {house: [[asm, sess, sitting, date_text], ...]}: sittings with PDFs of crawl.DOC_KINDS not in the zips;
                    family.py seeds them in the docs project. Run done.py again when NEVA_DOC_KINDS changes.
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
    docs = {}
    for f in sorted(data.glob("*/*.jsonl")):
        if f.parent.name == "text":
            continue
        rows = [(d["id"], d) for d in map(json.loads, f.open(encoding="utf-8"))]
        todo = {(d["assembly_id"], d["session_id"], d["sitting_id"], d.get("date_text", "")) for rid, d in rows
                for u, kind, _ in crawl.pdf_links([(rid, d)]) if kind in crawl.DOC_KINDS and crawl.bucket_path(u) not in done}
        docs.setdefault(f.parent.name, []).extend(sorted(todo))
    here = Path(__file__).parent
    (here / "docs.json").write_text(json.dumps({h: v for h, v in docs.items() if v}, separators=(",", ":")) + "\n")
    (here / "done.json").write_text(json.dumps({h: s for h, s in sessions.items() if s}, indent=0) + "\n")
    (here / "done-pdfs.txt.gz").write_bytes(gzip.compress(("\n".join(pdfs) + "\n").encode(), mtime=0))
    print(f"{sum(map(len, sessions.values()))} sessions, {len(pdfs)} PDFs, {sum(map(len, docs.values()))} sittings for docs")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
