"""store_docs: skips what the hub has, keeps what it got before a failure, and one dropped PDF does not stop the rest."""
import pytest
from scrape_hub_client import LocalHub

import crawl


class Hub(LocalHub):
    def __init__(self, have=()):
        super().__init__()
        self.have, self.got, self.failed = set(have), {}, []

    def known(self, ids):
        return [i for i in ids if i in self.have]

    def record(self, rid, data):
        self.got[rid] = data

    def failure(self, kind, key, reason="", **detail):
        self.failed.append(key)


class R:
    status_code, content = 200, b"%PDF-1"


def url(i):
    return f"https://cms.neva.gov.in/NeVA/X/{i}.pdf"


@pytest.fixture
def run(monkeypatch):
    def go(hub, n, drop=(), attempts=1):
        fetched = []
        rows = [("x/1/2/3", {"kind": "paper", "house": "x", "assembly_id": 1, "session_id": 2, "sitting_id": 3, "date": "2026-12-01",
                              "pdfs": [url(i) for i in range(n)]})]
        monkeypatch.setattr(crawl, "session_records", lambda *a: rows)
        monkeypatch.setattr(crawl.time, "sleep", lambda s: None)
        monkeypatch.setattr(crawl, "DEADLINE", float("inf"))
        monkeypatch.setattr(crawl, "timed_get", lambda h, s, u, **k: fetched.append(u) or (None if u in drop else R()))
        monkeypatch.delenv("SCRAPE_HUB_URL", raising=False)
        try:
            return crawl.store_docs(hub, None, {"house": "x", "asm": 1, "sess": 2}, attempts), fetched
        except crawl.Unreachable as e:
            return str(e), fetched
    return go


def test_skips_stored(run):
    hub = Hub(have=[crawl.doc_id(url(0))])
    assert run(hub, 3) == (2, [url(1), url(2)])
    assert hub.got[crawl.doc_id(url(1))]["sitting_id"] == 3


def test_one_dropped_pdf_keeps_the_rest(run):
    hub = Hub()
    msg, _ = run(hub, 30, drop=[url(4)])
    assert "1 of 30" in msg and len(hub.got) == 29 and not hub.failed     # the item fails, the next run needs one PDF
    hub = Hub()
    assert run(hub, 30, drop=[url(4)], attempts=5)[0] == 29 and hub.failed == [url(4)]


def test_site_down_stops_and_keeps_the_batch(run):
    hub = Hub()
    msg, fetched = run(hub, 30, drop=[url(i) for i in range(3, 30)])
    assert "5 in a row" in msg and len(fetched) == 8 and len(hub.got) == 3
