"""Loads the files of the neva-data repo into Postgres (schema `neva`), for queries on the box.

Tables: neva.record (one row per record of <house>/<asm>-<sess>.jsonl) and neva.pdf_text (one row per PDF of
text/<house>/<asm>-<sess>/<sitting>.jsonl). Each run empties both tables and loads them again (safe to run again).
One psql connection at a time. Run: python load_pg.py DATA_DIR [database]   (default database: ws_trideep)
"""
import csv
import io
import json
import subprocess
import sys
from pathlib import Path

DDL = """
create schema if not exists neva;
create table if not exists neva.record (id text primary key, house text, kind text, date date, data jsonb);
create table if not exists neva.pdf_text (id text, house text, session text, sitting text, kind text, method text, data jsonb,
                                         primary key (house, session, id));
create index if not exists record_house_kind on neva.record (house, kind);
truncate neva.record, neva.pdf_text;
"""


def psql(db, sql, rows=None):
    p = subprocess.Popen(["psql", "-d", db, "-v", "ON_ERROR_STOP=1", "-qc", sql], stdin=subprocess.PIPE if rows else None, text=True)
    if rows:
        w = csv.writer(p.stdin)
        for r in rows:
            w.writerow(r)
        p.stdin.close()
    if p.wait():
        sys.exit(f"psql failed: {sql[:60]}")


def records(data):
    for f in sorted(data.glob("*/*.jsonl")):
        for line in f.open(encoding="utf-8"):
            d = json.loads(line)
            yield d["id"], d["house"], d["kind"], d.get("date") or None, line.strip()


def texts(data):
    for f in sorted((data / "text").glob("*/*/*.jsonl")):
        for line in f.open(encoding="utf-8"):
            d = json.loads(line)
            yield d["id"], f.parent.parent.name, f.parent.name, f.stem, d.get("kind"), d.get("method"), line.strip()


def main():
    data, db = Path(sys.argv[1]), sys.argv[2] if len(sys.argv) > 2 else "ws_trideep"
    psql(db, DDL)
    psql(db, "\\copy neva.record (id, house, kind, date, data) from stdin with (format csv)", records(data))
    psql(db, "\\copy neva.pdf_text (id, house, session, sitting, kind, method, data) from stdin with (format csv)", texts(data))
    psql(db, "analyze neva.record; analyze neva.pdf_text;")


if __name__ == "__main__":
    main()
