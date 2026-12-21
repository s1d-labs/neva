"""The text of the PDFs in the bucket, read on a lent machine (OCR needs many cores). Same rules as pdf_text.py.

The machine gets no key: each job has a link to one PDF that stops to work after 3 days.
1. Team box:  eval "$(mybucket env)"; python ocr_vm.py jobs DIR     -> DIR/jobs.jsonl (for the machine), DIR/links.jsonl (stays here)
2. Machine:   OMP_THREAD_LIMIT=1 python ocr_vm.py run DIR [--workers N] [--limit N]    -> DIR/text.jsonl; run it again to go on
3. Team box:  python ocr_vm.py load DIR     -> ws_trideep, neva.pdf_text (rows of these PDFs are replaced, others stay)
A PDF that many records share is read once (sha256). Answers to questions come first, then the PDFs of neva-docs.
"""
import argparse
import csv
import hashlib
import json
import multiprocessing
import os
import random
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

import pdf_text

pdf_text.OCR_PAGES, pdf_text.MAX_CHARS = 500, 2_000_000      # more than on the GitHub runners: long papers and lists of business


def query(db, sql):
    p = subprocess.run(["psql", "-d", db, "-v", "ON_ERROR_STOP=1", "-AtF", "\t", "-c", sql], capture_output=True, text=True)
    if p.returncode:
        sys.exit(p.stderr)
    return [line.split("\t") for line in p.stdout.splitlines()]


def lang(house):
    return "+".join(dict.fromkeys([pdf_text.LANG.get(house, "eng"), "eng"]))


def place(rid):
    """(house, session, sitting) of a record id: house/asm/sess/sitting/..., or a house-wide bill or committee report."""
    p = rid.split("/")
    return (p[0], f"{p[1]}-{p[2]}", p[3]) if len(p) > 4 and p[2].isdigit() else (p[0], "-", None)


def jobs(d):
    import boto3
    s3 = boto3.client("s3", endpoint_url=os.environ["B2_ENDPOINT"] if "://" in os.environ["B2_ENDPOINT"] else "https://" + os.environ["B2_ENDPOINT"])
    links = "select distinct on (u) u, id from (select {id} id, data from {t} where {w} and data->>'kind'='question') q, lateral (values (data->>'pdf'), (data->>'pdf_regional')) v(u) where u like 'http%' order by u, id"
    names = ",".join(f"'{n}'" for n, in query("scrape_hub", "select name from projects where settings->>'family'='neva'"))
    rid = dict(query("scrape_hub", links.format(id="record_id", t="records", w=f"project in ({names})")))
    rid.update(query("ws_trideep", links.format(id="id", t="neva.record", w="true")))
    rows = [(u, k, s, b, "question", rid[u]) for u, k, s, b in query("ws_trideep", "select url, key, sha256, bytes from neva.answer_pdf where status='stored'") if u in rid]
    rows += query("scrape_hub", "select data->>'url', data->>'key', data->>'sha256', data->>'bytes', data->>'of', data->>'record' from records where project='neva-docs'")
    seen, out = set(), ([], [])
    with (d / "links.jsonl").open("w") as f:
        for u, key, sha, size, kind, r in rows:
            f.write(json.dumps({"sha256": sha, "url": u, "kind": kind, "record": r, "bytes": int(size)}) + "\n")
            if sha not in seen:
                seen.add(sha)
                link = s3.generate_presigned_url("get_object", Params={"Bucket": "s1d-labs-trideep", "Key": key}, ExpiresIn=3 * 86400)
                out[kind != "question"].append({"sha256": sha, "lang": lang(place(r)[0]), "link": link})
    for part in out:
        random.Random(1).shuffle(part)          # mixed houses, so the speed at the start is the speed of the run
    (d / "jobs.jsonl").write_text("".join(json.dumps(j) + "\n" for part in out for j in part))
    print(len(rows), "PDFs,", len(out[0]), "different answers and", len(out[1]), "different documents to read")


def one(job):
    try:
        for k in range(4):
            try:
                body = requests.get(job["link"], timeout=180).content
                if hashlib.sha256(body).hexdigest() == job["sha256"]:
                    break
            except requests.RequestException:
                pass
            time.sleep(5 * k)
        else:
            return {"sha256": job["sha256"], "error": "download"}
        with tempfile.NamedTemporaryFile(suffix=".pdf") as t, ThreadPoolExecutor(1) as pool:
            t.write(body)
            t.flush()
            fields, text = pdf_text.read_pdf(t.name, job["lang"], pool)
        cut = {"text_cut": len(text)} if len(text) > pdf_text.MAX_CHARS else {}
        return {"sha256": job["sha256"], "v": pdf_text.V, **fields, "text": text[:pdf_text.MAX_CHARS].replace("\0", ""), **cut}
    except Exception as e:
        return {"sha256": job["sha256"], "error": f"{type(e).__name__}: {str(e)[:150]}"}


def results(d):
    """{sha256: result} without the errors. The last line of a file that is still growing can be cut."""
    for line in (d / "text.jsonl").open(encoding="utf-8") if (d / "text.jsonl").exists() else []:
        if line.endswith("\n"):
            r = json.loads(line)
            if "error" not in r:
                yield r


def run(d, workers, limit):
    done = {r["sha256"] for r in results(d)}
    todo = [j for j in map(json.loads, (d / "jobs.jsonl").open()) if j["sha256"] not in done][:limit]
    print(len(done), "done before,", len(todo), "to read", flush=True)
    t0, n, pages, bad = time.time(), 0, 0, 0
    with (d / "text.jsonl").open("a", encoding="utf-8") as f, multiprocessing.Pool(workers) as pool:
        for r in pool.imap_unordered(one, todo):
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
            f.flush()
            n, pages, bad = n + 1, pages + r.get("pages", 0), bad + ("error" in r)
            if n % 1000 == 0 or n == len(todo):
                s = time.time() - t0
                print(f"{time.strftime('%H:%M')} {n} of {len(todo)} PDFs, {pages} pages, {bad} errors, {pages / s:.0f} pages/s, "
                      f"{(len(todo) - n) * s / n / 3600:.1f} h left", flush=True)


def load(d):
    by = {}
    for x in map(json.loads, (d / "links.jsonl").open()):
        by.setdefault(x["sha256"], []).append(x)
    p = subprocess.Popen(["psql", "-d", "ws_trideep", "-v", "ON_ERROR_STOP=1", "-q"], stdin=subprocess.PIPE, text=True)
    p.stdin.write("set statement_timeout = 0;\ncreate temp table l (like neva.pdf_text);\ncopy l from stdin with (format csv);\n")
    w, n = csv.writer(p.stdin, lineterminator="\n"), 0      # \n: the same line end as the \\. line
    for r in results(d):
        for x in by.get(r["sha256"], []):
            house, sess, sitting = place(x["record"])
            w.writerow((x["url"], house, sess, sitting, x["kind"], r["method"],
                        json.dumps({**r, "id": x["url"], "kind": x["kind"], "record": x["record"], "bytes": x["bytes"]}, ensure_ascii=False)))
            n += 1
    p.stdin.write("\\.\ninsert into neva.pdf_text select distinct on (house, session, id) * from l "
                  "on conflict (house, session, id) do update set sitting=excluded.sitting, kind=excluded.kind, method=excluded.method, data=excluded.data;\n"
                  "analyze neva.pdf_text;\n")
    p.stdin.close()
    if p.wait():
        sys.exit("psql failed")
    print(n, "rows")


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("cmd", choices=["jobs", "run", "load"])
    a.add_argument("dir", type=Path)
    a.add_argument("--workers", type=int, default=(os.cpu_count() or 2) + 16)      # some always wait for a download
    a.add_argument("--limit", type=int)
    a = a.parse_args()
    run(a.dir, a.workers, a.limit) if a.cmd == "run" else (jobs if a.cmd == "jobs" else load)(a.dir)
