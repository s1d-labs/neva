"""The answer PDFs of questions, straight from cms.neva.gov.in to the bucket, without the hub. For a team box: the box is in
Mumbai, so a file takes about 0.5 s there and 5 s on a GitHub runner (2026-12-18).

Run: eval "$(mybucket env --box)"; ~/.venvs/neva/bin/python fetch_answers.py [--limit N]
- URLs: the question records in ws_trideep (schema neva) and, for newer sessions, on the hub (neva-<house>).
- Files: from-box/neva/answers/pdf/<STATE>/..., the same path as in the hub projects. Nothing stays on the disk.
- Progress: ~/data/neva-answers/manifest.jsonl, one line per URL. Run it again to go on, and to fetch new answers and the URLs
  that got no answer. At the end the lines go to ws_trideep, table neva.answer_pdf.
- WORKERS: the lab's limit is 8 connections for one site, and neva-docs has 3 of them.
"""
import argparse
import hashlib
import json
import os
import queue
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote

import boto3
import requests
from botocore.config import Config

from crawl import DONE_PDFS, UA, bucket_path

WORKERS = 5        # downloads at the same time
UPLOADS = 30       # threads: an upload to the bucket takes longer than the download
BUCKET, PREFIX = "s1d-labs-trideep", "from-box/neva/answers/"
STATE = Path.home() / "data/neva-answers"
LINKS = """select distinct u from {table}, lateral (values (data->>'pdf'), (data->>'pdf_regional')) v(u)
           where {where} and data->>'kind' = 'question' and u like 'http%'"""


def psql(db, sql, stdin=None):
    r = subprocess.run(["psql", "-d", db, "-v", "ON_ERROR_STOP=1", "-At", "-c", sql], input=stdin, capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"psql {db}: {r.stderr.strip()}")
    return r.stdout.splitlines()


def source(url):
    """The address to fetch: Puducherry links name neva.gov.in (404), and some paths hold spaces."""
    return quote(url.strip().replace("://neva.gov.in/", "://cms.neva.gov.in/", 1), safe=":/?&=%#")


def todo_urls(urls, manifest):
    """One URL for each bucket path that is not finished: not in the GitHub run's zips, not stored and not dead (manifest)."""
    seen = {bucket_path(m["url"]) for m in manifest if m["status"] != "no answer"} | DONE_PDFS
    out = []
    for u in urls:
        if bucket_path(u) not in seen:
            seen.add(bucket_path(u))
            out.append(u)
    return out


class Fetcher:
    def __init__(self, s3, log):
        self.s3, self.log, self.lock = s3, log, threading.Lock()
        self.sessions = queue.Queue()           # WORKERS sessions for all threads: never more connections to the site
        for _ in range(WORKERS):
            self.sessions.put(requests.Session())
        self.stop, self.refused, self.silent, self.n, self.size, self.t0 = "", 0, 0, 0, 0, time.time()

    def one(self, url):
        if self.stop:
            return
        s = self.sessions.get()
        try:
            r = s.get(source(url), timeout=120, headers={"User-Agent": UA})
            code, body = r.status_code, r.content
        except requests.RequestException:
            code, body = None, b""
        finally:
            self.sessions.put(s)
        if code == 200 and body.startswith(b"%PDF"):
            key = PREFIX + bucket_path(url)
            self.s3.put_object(Bucket=BUCKET, Key=key, Body=body, ContentType="application/pdf")
            m = {"url": url, "status": "stored", "key": key, "bytes": len(body), "sha256": hashlib.sha256(body).hexdigest()}
        elif code is None or code in (403, 429) or code >= 500:
            m = {"url": url, "status": "no answer", "reason": f"HTTP {code}"}
        else:
            m = {"url": url, "status": "missing", "reason": f"HTTP {code}, {len(body)} bytes"}
        with self.lock:
            self.log.write(json.dumps({**m, "at": time.strftime("%Y-%m-%dT%H:%M:%S%z")}) + "\n")
            self.log.flush()
            self.n, self.size = self.n + 1, self.size + len(body)
            self.refused = self.refused + 1 if code in (403, 429) else 0
            self.silent = self.silent + 1 if m["status"] == "no answer" else 0
            if self.refused >= 10:          # lab rule: on a sustained 403 or 429, stop and ask a person
                self.stop = "the site refuses requests (403/429): ask before the next run"
            elif self.silent >= 100:
                self.stop = "the site does not answer: run again later"
            if self.n % 500 == 0:
                print(f"{self.n} done, {self.size / 1e9:.1f} GB, {self.n / (time.time() - self.t0):.1f} files/s", flush=True)
        if m["status"] == "no answer":
            time.sleep(min(60, 2 * self.silent))


def safe(f, url):
    try:
        f.one(url)
    except Exception as e:                  # the bucket refused the file: a full bucket or a bad key is the same for all files
        f.stop = f"{type(e).__name__}: {str(e)[:200]}"


def load(manifest_file):
    """The last line of each URL -> ws_trideep, neva.answer_pdf."""
    last = {m["url"]: m for m in map(json.loads, manifest_file.open())}
    rows = "\n".join(json.dumps(m).replace("\\", "\\\\") for m in last.values())
    psql("ws_trideep", "create table if not exists neva.answer_pdf (url text primary key, status text, key text, bytes bigint, sha256 text, reason text, at timestamptz)")
    psql("ws_trideep", "drop table if exists neva.answer_pdf_load; create table neva.answer_pdf_load (d jsonb)")
    psql("ws_trideep", "copy neva.answer_pdf_load from stdin", rows + "\n")
    psql("ws_trideep", """begin; truncate neva.answer_pdf; insert into neva.answer_pdf select d->>'url', d->>'status', d->>'key', (d->>'bytes')::bigint,
         d->>'sha256', d->>'reason', (d->>'at')::timestamptz from neva.answer_pdf_load; drop table neva.answer_pdf_load; commit""")
    print("ws_trideep.neva.answer_pdf:", len(last), "rows")


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--limit", type=int)
    limit = a.parse_args().limit
    STATE.mkdir(parents=True, exist_ok=True)
    file = STATE / "manifest.jsonl"
    file.touch()
    names = ",".join(f"'{n}'" for n in psql("scrape_hub", "select name from projects where settings->>'family' = 'neva'"))
    urls = psql("ws_trideep", LINKS.format(table="neva.record", where="true")) + psql("scrape_hub", LINKS.format(table="records", where=f"project in ({names})"))
    todo = todo_urls(urls, map(json.loads, file.open()))[:limit]
    print(len(urls), "links,", len(todo), "to fetch", flush=True)
    endpoint = next(v for k, v in os.environ.items() if "ENDPOINT" in k)
    with file.open("a") as log, ThreadPoolExecutor(UPLOADS) as pool:
        f = Fetcher(boto3.client("s3", endpoint_url=endpoint, config=Config(max_pool_connections=UPLOADS)), log)
        list(pool.map(lambda u: safe(f, u), todo))
    print(f"{f.n} done, {f.size / 1e9:.2f} GB, {f.n / max(1, time.time() - f.t0):.1f} files/s. {f.stop or 'Finished.'}", flush=True)
    load(file)
    sys.exit(1 if f.stop else 0)


if __name__ == "__main__":
    main()
