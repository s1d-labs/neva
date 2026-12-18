"""What this family scrapes: one project per NeVA house site (<house>.neva.gov.in), one queue item per session.

houses.json (written by discover.py) lists the sessions. The newest session of each house gets the ISO week in its key, so the
weekly setup run collects it again (new sittings, answers laid later). The session before it is collected again each month. Older
sessions are collected once.
"""
import html
import json
import re
from datetime import date
from pathlib import Path

HERE = Path(__file__).parent
FAMILY = json.loads((HERE / "scrape.json").read_text())["family"]
HOUSES = json.loads((HERE / "houses.json").read_text()) if (HERE / "houses.json").exists() else {}
# sessions the GitHub run collected already (done.py): not seeded again, except the newest session of each house
DONE = json.loads((HERE / "done.json").read_text()) if (HERE / "done.json").exists() else {}
# sittings with PDFs still to store (done.py), for the projects neva-docs and neva-answers
DOCS = json.loads((HERE / "docs.json").read_text()) if (HERE / "docs.json").exists() else {}
ANSWERS = json.loads((HERE / "answers.json").read_text()) if (HERE / "answers.json").exists() else {}
WEEK = "{}w{:02d}".format(*date.today().isocalendar()[:2])
MONTH = date.today().strftime("%Ym%m")


def name(title):
    """'Welcome to Bihar Council Legislative session and proceedings | National eVidhan Application' -> 'Bihar Council'."""
    return re.sub(r"^Welcome to |\s*Legislative session and proceedings.*$", "", html.unescape(title)).strip()


def fresh(k):
    """The key suffix of the k-th newest session: the newest is read again every week, the one before it every month (answers and
    papers laid after it closed), older ones once."""
    return {0: f"@{WEEK}", 1: f"@{MONTH}"}.get(k, "")


def items(house, sessions):
    out, done = [], set(DONE.get(house, []))
    for k, (asm, sess, sname) in enumerate(sessions):         # sessions: newest first (discover.py sorts them)
        if not fresh(k) and f"{asm}-{sess}" in done:
            continue
        out.append({"key": f"{asm}-{sess}{fresh(k)}", "payload": {"house": house, "asm": asm, "sess": sess, "name": sname}})
    return out + [extras(house, sessions, "extras")]


def extras(house, sessions, prefix):
    """The weekly item of the house-wide lists (bills of each assembly, committee reports)."""
    return {"key": f"{prefix}@{WEEK}", "payload": {"house": house, "extras": True,
                                                    "assemblies": list(dict.fromkeys(a for a, _, _ in sessions))}}


def doc_items(sittings, lists=True):
    """The sittings of done.py once, then the PDFs of the two newest sessions and (lists) the house-wide lists again and again.
    The task skips PDFs that the hub has, so a repeat costs only the list pages."""
    out = [{"key": f"{h}/{a}-{s}/{d}", "payload": {"house": h, "asm": a, "sess": s, "sitting": d, "date": t}}
           for h, v in sittings.items() for a, s, d, t in v]
    for h, v in HOUSES.items():
        for k, (a, s, sname) in enumerate(v["sessions"][:2]):
            out.append({"key": f"{h}/{a}-{s}{fresh(k)}", "payload": {"house": h, "asm": a, "sess": s, "name": sname}})
        if lists and v["sessions"]:
            out.append(extras(h, v["sessions"], f"{h}/extras"))
    return out


PROJECTS = [
    {
        "name": f"{FAMILY}-{h}",
        "title": f"NeVA: {name(v['title'])} ({h}.neva.gov.in)",
        "task": "crawl",
        "target": f"{h}.neva.gov.in",
        "env": {},
        "probe": f"{FAMILY}:{h}.neva.gov.in",
        "unit_label": "session", "record_label": "question, business item, paper, debate or sitting",
        "items": items(h, v["sessions"]),
    }
    for h, v in HOUSES.items() if v["sessions"]
]

PROBES = [{"name": p["probe"], "url": f"https://{p['target']}/", "expect": "eVidhan"} for p in PROJECTS]

# The PDFs: one project on the host that keeps them all (cms.neva.gov.in), so the hub caps the workers on it.
PROJECTS.append({
    "name": f"{FAMILY}-docs", "title": "NeVA: PDFs of debates, business, papers, bills and committee reports (cms.neva.gov.in)",
    "task": "docs", "target": "cms.neva.gov.in", "env": {"NEVA_DOC_KINDS": "debate,business,paper,bill,committee_report"},
    "probe": f"{FAMILY}:cms.neva.gov.in", "unit_label": "sitting", "record_label": "document", "items": doc_items(DOCS),
    "max_workers": 3,   # the hub counts workers per host: neva-answers stops at 2, so the third slot keeps the weekly PDFs moving
})
# The answer PDFs of questions (~187k, ~480 GB): a project of its own, because the hub does not open the done sittings of neva-docs again.
PROJECTS.append({
    "name": f"{FAMILY}-answers", "title": "NeVA: answer PDFs of questions (cms.neva.gov.in)",
    "task": "docs", "target": "cms.neva.gov.in", "env": {"NEVA_DOC_KINDS": "question"},
    "probe": f"{FAMILY}:cms.neva.gov.in", "unit_label": "sitting", "record_label": "document", "items": doc_items(ANSWERS, lists=False),
})
PROBES.append({"name": f"{FAMILY}:cms.neva.gov.in", "url": "https://cms.neva.gov.in/", "expect": "NeVA CMS"})
