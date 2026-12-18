"""The `crawl` task of the neva family (NeVA, the National e-Vidhan Application of the state legislatures).

One queue item = one session of one house: {"house", "asm", "sess", "name"}. For each sitting date of the session the task reads
four HTML fragments that the house site's own pages load:
  questions        /Home/DigitalLibrarySearchList?filterType=0   (all question types: question text, type, member, ministry, department, answer PDF)
  list of business /Business/FetchDataListLobBySearch
  papers laid      /Business/FetchDataListPapersToBeLaidBySearch
  debates          /Business/FetchDataListVerbatimDebatesBySearch (the verbatim debate PDF of the sitting)
The site keeps the language in the session; the task switches it to English first, so dates read "07/Dec/2026". The text of
questions stays in the language the house wrote it in.

The `docs` task (python crawl.py docs) takes one sitting {"house", "asm", "sess", "sitting", "date"} or a whole session (no
"sitting"), reads the same lists and puts every PDF that they link in the bucket, one `document` record each. to_files.py runs the crawl without the hub.

Try it without the hub: python crawl.py --local hpvs 14 13
"""
import gzip
import json
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path

import requests
from bs4 import BeautifulSoup
from scrape_hub_client import HubClient, LocalHub, stop_flag, timed_get

PROJECT = os.environ.get("SCRAPE_POOL_PROJECT", "")
DOCS = False                                         # True for the `docs` task (python crawl.py docs)
BUDGET = float(os.environ.get("SCRAPE_MAX_HOURS", "1")) * 3600
# No new claim in the last 15 min. One crawl item, raj 1-5 (84 sittings, ~19 min), is longer: a cut item sends no
# records, and the hub gives it to a new run after 5 min.
DEADLINE = time.time() + BUDGET - min(900, BUDGET / 3)
UA = "s1d-labs scraper (https://github.com/s1d-labs)"
LANG_EN = "7C4F28F6-02FC-4627-993D-E255037531AD"      # the same GUID on every house site (checked on 6 hosts, 2026-12-11)


class Unreachable(Exception):
    """The site did not answer, or refused (403/429/503): the item fails and the hub retries it later."""


def base(house):
    return f"https://{house}.neva.gov.in"


def clean(s):
    return re.sub(r"[ \t\r\f\v ]+", " ", s or "").strip()


BLOCKS = ["p", "div", "tr", "li", "table", "h1", "h2", "h3", "h4", "h5", "h6"]


def text(el):
    """Text of a cell, one line per paragraph, table row or <br> (a table inside a question stays in its text). Line breaks
    of the HTML source are spaces."""
    if el is None:
        return ""
    for br in el.find_all("br"):
        br.replace_with("\x1e")
    for b in el.find_all(BLOCKS):
        b.append("\x1e")
    return "\n".join(x for x in (re.sub(r"\s+", " ", line).strip() for line in el.get_text(" ").split("\x1e")) if x)


def rows(html):
    """The top-level rows of the first table of a fragment (not the rows of a table inside a cell)."""
    t = BeautifulSoup(html, "html.parser").find("table")
    out = []
    for child in t.find_all(["thead", "tbody", "tr"], recursive=False) if t else []:
        out += [child] if child.name == "tr" else child.find_all("tr", recursive=False)
    return out


def pdfs(el):
    return [a["href"].strip() for a in el.find_all("a", href=True) if ".pdf" in a["href"].lower()] if el else []


def iso(d):
    """'07/Dec/2026' or '25/Sep/2026 2nd sitting' -> the ISO date; None when the site wrote another form."""
    m = re.match(r"\s*(\d{1,2})[/-]([A-Za-z]{3,9})[/-](\d{4})", d or "")
    for f in ("%d %b %Y", "%d %B %Y"):
        try:
            return datetime.strptime(" ".join(m.groups()), f).date().isoformat() if m else None
        except ValueError:
            pass
    return None


def parse_dates(js):
    """SessionChangeNew JSON -> [(sitting_id, date_text)] without the 'Select' entry."""
    return [(d["SessionDateId"], clean(d["SessionDate"])) for d in js if d.get("SessionDateId")]


QTYPE = {"starred": "S", "unstarred": "U", "short notice": "SN"}


def qtype_code(cat):
    c = clean(cat).lower().replace("questions", "").replace("question", "").strip()
    return QTYPE.get(c) or re.sub(r"[^a-z0-9]+", "", c) or "X"


TYPE = {"S": "STARRED", "U": "UNSTARRED", "SN": "SHORT NOTICE"}


def parse_questions(html):
    """Digital Library question table -> [dict] with the field names of the parliament families (number, type, members,
    subject, question_text, ministry, pdf). Columns (9): no, title ('Q.No <b>N</b>' + subject), question, category,
    member ('NAME (AC no)'), ministry, department, answer PDF, regional answer PDF."""
    out = []
    for tr in rows(html):
        td = tr.find_all("td", recursive=False)
        if len(td) < 9:
            continue
        b = td[1].find("b")
        qno = clean(b.get_text()) if b else ""
        if b:
            b.extract()
        subject = re.sub(r"^\s*Q\.?\s*No\.?\s*", "", text(td[1])).strip()
        member = clean(td[4].get_text(" "))
        m = re.match(r"^(.*?)\s*\((\d{1,3})\)\s*$", member)
        qtype = clean(td[3].get_text(" "))
        out.append({"row": clean(td[0].get_text()), "number": int(qno) if qno.isdigit() else (qno or None),
                    "subject": subject, "question_text": text(td[2]), "type": TYPE.get(qtype_code(qtype), qtype),
                    "members": [m.group(1) if m else member] if member else [], "member_ac_no": int(m.group(2)) if m else None,
                    "ministry": clean(td[5].get_text(" ")), "department": clean(td[6].get_text(" ")),
                    "pdf": (pdfs(td[7]) or [None])[0], "pdf_regional": (pdfs(td[8]) or [None])[0]})
    return out


def parse_items(html):
    """List of business / papers laid table -> [{row, text, pdfs}]: one per numbered row ('4.1.2')."""
    out = []
    for tr in rows(html):
        td = tr.find_all("td", recursive=False)
        if len(td) < 2:
            continue
        out.append({"row": clean(td[0].get_text()), "text": text(td[1]), "pdfs": [p for c in td[2:] for p in pdfs(c)]})
    return out


def parse_pdf_links(html):
    """Unique PDF links of a fragment (the verbatim debate of a sitting), in page order."""
    return list(dict.fromkeys(pdfs(BeautifulSoup(html, "html.parser"))))


def parse_table(html):
    """A list table with a header row (bills, committee reports) -> [{row, cells: {header: text}, pdfs}]."""
    trs = rows(html)
    if not trs:
        return []
    head = [clean(c.get_text(" ")) for c in trs[0].find_all(["th", "td"], recursive=False)]
    out = []
    for tr in trs[1:]:
        td = tr.find_all("td", recursive=False)
        if len(td) < 2:
            continue
        out.append({"row": clean(td[0].get_text()), "cells": {h: text(c) for h, c in zip(head[1:], td[1:]) if h},
                    "pdfs": [u for c in td for u in pdfs(c)]})
    return out


def get(hub, s, url, params=None, optional=False):
    """Page text; None for an optional page the house does not serve (HTTP 404/500). Raises Unreachable on no answer or refusal."""
    r = timed_get(hub, s, url, params=params, timeout=60, headers={"User-Agent": UA})
    time.sleep(max(2.0, hub.settings.get("delay_ms", 2000) / 1000))
    if r is None or r.status_code in (403, 429, 503) or (r.status_code != 200 and not optional):
        raise Unreachable(f"{url.split('.gov.in')[-1]}: {'no answer' if r is None else r.status_code}")
    if r.status_code != 200:
        return None
    r.encoding = "utf-8"
    return r.text


def english(hub, s, house):
    get(hub, s, base(house) + "/")
    get(hub, s, base(house) + "/Home/ChangeInEngCulture", {"lang": LANG_EN, "langCulCode": "en-US"})


def sitting_records(hub, s, house, asm, sess, did, dtext, name=""):
    """[(record_id, data)] of one sitting: its questions, business, papers and debates, then the 'sitting' record itself."""
    B, q = base(house), {"AssId": asm, "SessId": sess, "SessDateId": did}
    common = {"house": house, "assembly_id": asm, "session_id": sess, "session_name": name,
              "sitting_id": did, "date": iso(dtext), "date_text": dtext}
    pre = f"{house}/{asm}/{sess}/{did}"
    out, seen = [], set()
    qs = parse_questions(get(hub, s, B + "/Home/DigitalLibrarySearchList",
                             {"AssId": asm, "SessId": sess, "filterType": 0, "sesiondatetid": did, "searchText": ""}))
    for x in qs:
        rid = f"{pre}/q/{qtype_code(x['type'])}{x['number'] if x['number'] is not None else 'r' + x['row']}"
        rid = rid if rid not in seen else f"{rid}-r{x['row']}"
        seen.add(rid)
        out.append((rid, {"kind": "question", **common, **x}))
    counts = {"questions": len(qs)}
    for kind, path in (("business", "/Business/FetchDataListLobBySearch"), ("paper", "/Business/FetchDataListPapersToBeLaidBySearch")):
        page = get(hub, s, B + path, {**q, "SessDate": ""}, optional=True)
        rows = parse_items(page) if page else []
        for k, x in enumerate(rows):  # id = place in the list: the row labels repeat in some houses (Haryana, Rajasthan)
            out.append((f"{pre}/{kind}/{k}", {"kind": kind, **common, **x}))
        counts[kind] = len(rows) if page is not None else None
    page = get(hub, s, B + "/Business/FetchDataListVerbatimDebatesBySearch", q, optional=True)
    deb = parse_pdf_links(page) if page else []
    for k, url in enumerate(deb):
        out.append((f"{pre}/debate/{k}", {"kind": "debate", **common, "pdf": url}))
    counts["debate"] = len(deb)
    out.append((pre, {"kind": "sitting", **common, "counts": counts}))
    return out


def extra_records(hub, s, p):
    """[(record_id, data)] of the house-wide lists (an `extras` item): the bills of each assembly and the committee reports.
    Most houses fill only the current assembly's bills; committee reports are rare (Bihar: 20, 2026-12-12)."""
    house = p["house"]
    english(hub, s, house)
    page = get(hub, s, base(house) + "/Bill", optional=True) or ""
    code = (re.search(r"HouseCode = '([A-Z]{2,4})'", page) or [None, ""])[1]
    bicameral = (re.search(r"IsBicameral = '(True|False)'", page) or [None, "False"])[1]
    out, seen = [], set()
    for asm in p.get("assemblies", []) if code else []:
        html = get(hub, s, base(house) + "/Bill/FetchDataListBillsBySearch", optional=True, params={
            "BillStatusId": 0, "BillTypeId": 0, "BillCategoryId": 0, "BillTitle": "", "AssemblyID": asm, "SessionID": 0,
            "MinistryId": 0, "FromYear": 0, "ToYear": 0, "IsBicameral": bicameral, "HouseCode": code})
        for k, x in enumerate(parse_table(html or "")):
            num = clean(x["cells"].get("Bill Number", "")) or f"r{k}"   # the list is newest first: the place in it moves
            rid = f"{house}/{asm}/bill/{re.sub(r'[^A-Za-z0-9]+', '_', num)}"
            rid = rid if rid not in seen else f"{rid}-{k}"
            seen.add(rid)
            out.append((rid, {"kind": "bill", "house": house, "assembly_id": asm, **x}))
    for cat in (1, 2, 3, 4):   # annual activities, standing committees, C&AG, other committees
        html = get(hub, s, base(house) + "/Committee/FetchCommitteeReport", {"category": cat}, optional=True)
        for k, x in enumerate(parse_table(html or "")):
            key = re.sub(r"[^A-Za-z0-9]+", "_", x["pdfs"][0].rsplit("/", 1)[-1])[:120] if x["pdfs"] else f"r{k}"
            rid = f"{house}/committee_report/{cat}/{key}"
            rid = rid if rid not in seen else f"{rid}-{k}"     # some rows repeat the same PDF
            seen.add(rid)
            out.append((rid, {"kind": "committee_report", "house": house, "category": cat, **x}))
    return out


def session_records(hub, s, p):
    """[(record_id, data)] of one session (a crawl item): every sitting of it."""
    house, asm, sess = p["house"], p["asm"], p["sess"]
    english(hub, s, house)
    js = json.loads(get(hub, s, base(house) + "/Home/SessionChangeNew", {"AssemblyId": asm, "SessionId": sess}))
    return [r for did, dtext in parse_dates(js) for r in sitting_records(hub, s, house, asm, sess, did, dtext, p.get("name", ""))]


def pdf_links(rows):
    """[(url, kind, record_id)] of every PDF that the records of a sitting point to, each URL once."""
    out = {}
    for rid, d in rows:
        for u in [d.get("pdf"), d.get("pdf_regional"), *d.get("pdfs", [])]:
            if u and u.startswith("http") and u not in out:
                out[u] = (u, d["kind"], rid)
    return list(out.values())


def bucket_path(url):
    """'https://cms.neva.gov.in/NeVA/HPVS/FileStructures//PaperLaid/14/13/Signed/x.pdf' -> 'pdf/HPVS/FileStructures/PaperLaid/14/13/Signed/x.pdf'."""
    path = re.sub(r"^https?://[^/]+/(?:NeVA/)?", "", url.split("?")[0])
    return "pdf/" + "/".join(re.sub(r"[^A-Za-z0-9._-]", "_", seg) for seg in path.split("/") if seg not in ("", ".", ".."))


def done_pdfs():
    """Bucket paths of the PDFs that the GitHub run read already (done.py): their text and zips are in the bucket."""
    f = Path(__file__).parent / "done-pdfs.txt.gz"
    return set(gzip.decompress(f.read_bytes()).decode().split()) if f.exists() else set()


DONE_PDFS = done_pdfs()


# The kinds of record whose PDFs the docs task stores. shortcut: answer PDFs of questions (~207k, ~480 GB) are left out
# by default because they do not fit in the 500 GB bucket; add "question" to NEVA_DOC_KINDS when there is room.
DOC_KINDS = set(os.environ.get("NEVA_DOC_KINDS", "debate,business,paper,bill,committee_report").split(","))


def stored(hub, ids):
    """The record ids the hub already has. Empty for LocalHub and scrape-check's stand-in hub, which have no known-records route."""
    if not ids or not hasattr(hub, "known") or "127.0.0.1" in os.environ.get("SCRAPE_HUB_URL", ""):
        return set()
    return set(hub.known(ids))


def doc_id(url):
    return f"doc/{bucket_path(url)}"


def store_docs(hub, s, p, attempts=1, stop=None):
    """One docs item (a sitting, a session without "sitting", or the `extras` of a house): its PDFs into the bucket, one 'document'
    record each. Returns how many it stored. PDFs that the hub has are skipped and each batch is recorded at once, so a cut or
    failed item goes on where it stopped (Odisha's list of 2,105 committee PDFs takes many runs)."""
    if p.get("extras"):
        rows = extra_records(hub, s, p)
    elif p.get("sitting") is None:
        rows = session_records(hub, s, p)
    else:
        english(hub, s, p["house"])
        rows = sitting_records(hub, s, p["house"], p["asm"], p["sess"], p["sitting"], p.get("date", ""))
    data = dict(rows)
    links = [x for x in pdf_links(rows) if x[1] in DOC_KINDS]
    todo = [x for x in links if bucket_path(x[0]) not in DONE_PDFS]
    have = stored(hub, [doc_id(u) for u, _, _ in todo])
    todo = [x for x in todo if doc_id(x[0]) not in have]
    hub.metric("pdf_done_before", len(links) - len(todo))
    n, batch, dropped, in_a_row = 0, [], 0, 0
    try:
        for url, kind, rid in todo:
            if time.time() > DEADLINE or (stop and stop.is_set()):
                raise Unreachable("out of time, the next run goes on")
            r = timed_get(hub, s, url.replace("://neva.gov.in/", "://cms.neva.gov.in/", 1),   # Puducherry links name neva.gov.in (404)
                          timeout=120, headers={"User-Agent": UA})
            time.sleep(max(2.0, hub.settings.get("delay_ms", 2000) / 1000))
            if r is not None and r.status_code in (403, 429, 503):
                raise Unreachable(f"pdf: {r.status_code}")
            if r is None:                           # one dropped download does not stop the item; five in a row do
                dropped, in_a_row = dropped + 1, in_a_row + 1
                if in_a_row >= 5:
                    raise Unreachable("pdf: no answer, 5 in a row")
                if attempts >= 5:
                    hub.failure("pdf_missing", url, "no answer", record=rid)
                continue
            in_a_row = 0
            if r.status_code != 200 or not r.content.startswith(b"%PDF"):
                hub.failure("pdf_missing", url, f"HTTP {r.status_code}, {len(r.content)} bytes", record=rid)
                continue
            batch.append((url, kind, rid, data[rid], r.content))
            if len(batch) >= 20:
                n, batch = n + upload(hub, batch), []
    finally:
        n += upload(hub, batch)
    if dropped and attempts < 5:
        raise Unreachable(f"pdf: no answer for {dropped} of {len(todo)}")
    return n


def upload(hub, batch):
    """Puts the PDFs in the bucket and records them at once."""
    if not batch:
        return 0
    files = hub.upload_many([(bucket_path(url), body, "application/pdf") for url, _, _, _, body in batch])
    for f, (url, kind, rid, d, _) in zip(files, batch):
        hub.record(f"doc/{f['path']}", {"kind": "document", **{k: d.get(k) for k in ("house", "assembly_id", "session_id", "sitting_id", "date")},
                                        "url": url, "of": kind, "record": rid, "key": f["key"], "bytes": f["bytes"], "sha256": f["sha256"]})
        if hasattr(hub, "clear_failure"):
            hub.clear_failure("pdf_missing", url)    # a link that was dead before works now
    hub.flush()
    return len(files)


def local(house, asm, sess):
    hub = LocalHub()
    rows = session_records(hub, requests.Session(), {"house": house, "asm": int(asm), "sess": int(sess)})
    for rid, data in rows:
        print(json.dumps({"record_id": rid, "data": data}, ensure_ascii=False))
    print(f"{len(rows)} records, counters {hub.counts}", file=sys.stderr)


def main():
    stop = stop_flag()
    hub = HubClient(PROJECT, job_index=int(os.environ.get("SCRAPE_JOB_INDEX", "0")), total_jobs=int(os.environ.get("SCRAPE_TOTAL_JOBS", "1")))
    try:
        while time.time() < DEADLINE and not stop.is_set():
            if hub.settings.get("paused"):
                time.sleep(30)
                continue
            items = hub.claim(1, steal=True, retry_failed=True)
            if not items and hub.settings.get("paused"):  # the claim answer carries the pause: wait, the queue is not empty
                time.sleep(10)
                continue
            if not items:
                break
            it = items[0]
            try:
                pl = it["payload"]
                if DOCS:
                    rows, n = [], store_docs(hub, requests.Session(), pl, it.get("attempts", 1), stop)
                else:
                    rows = (extra_records if pl.get("extras") else session_records)(hub, requests.Session(), pl)
                    n = len(rows)
            except (Unreachable, ValueError) as e:      # ValueError: the dates call did not return JSON
                hub.complete([it["key"]], "failed", error=str(e)[:200])
                continue
            for rid, data in rows:
                hub.record(rid, data)
            hub.complete([it["key"]], "done", fetched=n)
        if stop.is_set():
            hub.close("failed", "stopped by signal")
        else:
            hub.close()
    except BaseException as e:
        hub.close("failed", f"{type(e).__name__}: {e}"[:200])
        raise


if __name__ == "__main__":
    DOCS = sys.argv[1:2] == ["docs"]
    if sys.argv[1:2] == ["--local"]:
        local(*sys.argv[2:5])
    else:
        main()
