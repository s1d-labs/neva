import io
import json

import pytest

pytest.importorskip("boto3")        # only the box script needs it
import fetch_answers as fa  # noqa: E402

U = "https://cms.neva.gov.in/NeVA/X/{}.pdf"


class R:
    def __init__(self, code, body=b""):
        self.status_code, self.content = code, body


def go(answers):
    log, put = io.StringIO(), []
    f = fa.Fetcher(type("S3", (), {"put_object": lambda self, **k: put.append(k["Key"])})(), log)
    f.sessions = fa.queue.Queue()
    f.sessions.put(type("S", (), {"get": lambda self, u, **k: answers.pop(0)})())
    fa.time.sleep = lambda s: None
    for i in range(len(answers)):
        f.one(U.format(i))
    return f, [json.loads(x)["status"] for x in log.getvalue().splitlines()], put


def test_statuses_and_stop_on_refusal():
    f, st, put = go([R(200, b"%PDF-1"), R(404), R(200, b"<html>"), R(500)])
    assert st == ["stored", "missing", "missing", "no answer"] and put == ["from-box/neva/answers/pdf/X/0.pdf"] and not f.stop
    f, st, _ = go([R(403)] * 12)
    assert "refuses" in f.stop and len(st) == 10


def test_todo_skips_finished_and_retries_no_answer():
    m = [{"url": U.format(1), "status": "stored"}, {"url": U.format(2), "status": "no answer"}, {"url": U.format(3), "status": "missing"}]
    assert fa.todo_urls([U.format(i) for i in (1, 2, 3, 4, 4)], m) == [U.format(2), U.format(4)]
    assert fa.source("https://neva.gov.in/a b.pdf") == "https://cms.neva.gov.in/a%20b.pdf"
