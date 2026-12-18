"""The skip lists of done.py: family.py does not seed done sessions (but keeps the newest), crawl.py knows the done PDFs."""
import crawl
import family


def test_done_sessions_not_seeded(monkeypatch):
    monkeypatch.setattr(family, "DONE", {"x": ["5-2", "5-1"]})
    keys = [i["key"] for i in family.items("x", [(5, 3, "c"), (5, 2, "b"), (5, 1, "a")])]
    assert keys == [f"5-3@{family.WEEK}", f"5-2@{family.MONTH}", f"extras@{family.WEEK}"]
    keys = [i["key"] for i in family.items("x", [(5, 2, "b"), (5, 1, "a")])]
    assert keys == [f"5-2@{family.WEEK}", f"5-1@{family.MONTH}", f"extras@{family.WEEK}"]                  # the newest session is collected again (new sittings)


def test_docs_and_answers_projects():
    docs, answers = (next(p for p in family.PROJECTS if p["name"] == f"neva-{n}") for n in ("docs", "answers"))
    assert "question" not in docs["env"]["NEVA_DOC_KINDS"].split(",") and answers["env"]["NEVA_DOC_KINDS"] == "question"
    assert len(answers["items"]) > 3000 and not any(i["payload"].get("extras") for i in answers["items"])
    assert all(len({i["key"] for i in p["items"]}) == len(p["items"]) for p in family.PROJECTS)


def test_done_lists_in_repo():
    assert len(family.DONE) > 30 and sum(map(len, family.DONE.values())) > 2000
    assert len(crawl.DONE_PDFS) > 20000 and all(p.startswith("pdf/") for p in crawl.DONE_PDFS)
