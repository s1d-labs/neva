"""Parsing tests on saved NeVA fragments (no network). Pages: Himachal (hpvs) assembly 14 session 13, Bihar (bla) 18/4."""
import json
from pathlib import Path

import crawl

PAGES = Path(__file__).parent / "pages"


def page(name):
    return (PAGES / name).read_text(encoding="utf-8")


def test_dates_in_english_give_iso_dates():
    ds = crawl.parse_dates(json.loads(page("hp-dates.json")))
    assert ds[0] == (2247, "21/Nov/2026") and len(ds) == 6
    assert crawl.iso("21/Nov/2026") == "2026-11-21" and crawl.iso("21 नवम्बर, 2026") is None
    assert crawl.iso("25/Sep/2026 2nd sitting") == "2026-09-25" and crawl.iso("") is None and crawl.iso("31/Feb/2026") is None


def test_hp_questions_all_types():
    qs = crawl.parse_questions(page("hp-questions.html"))
    assert len(qs) == 6
    assert {q["type"] for q in qs} == {"STARRED", "UNSTARRED"}
    q = qs[0]
    assert isinstance(q["number"], int) and q["subject"] and "Q.No" not in q["subject"]
    assert q["question_text"].startswith("(क)") and "\n" in q["question_text"]
    assert q["pdf"].startswith("https://cms.neva.gov.in/NeVA/HPVS/FileStructures//PaperLaid/14/13/")
    assert len(q["members"]) == 1 and q["ministry"] and q["department"]


def test_bihar_member_carries_the_seat_number():
    qs = crawl.parse_questions(page("bla-questions.html"))
    assert len(qs) == 4
    q = qs[0]
    assert (q["number"], q["members"], q["member_ac_no"]) == (473, ["SANGITA DEVI"], 65)
    assert q["subject"] == "सड़क का चौड़ीकरण" and q["type"] == "STARRED"
    assert q["pdf"].endswith("18_4_S_12120_V1_signed.pdf") and q["pdf_regional"] is None


def test_business_and_papers():
    lob = crawl.parse_items(page("hp-business.html"))
    assert lob[0]["row"] == "1" and lob[0]["pdfs"] == []
    assert any(x["pdfs"] for x in lob)
    papers = crawl.parse_items(page("hp-papers.html"))
    assert papers[0]["row"] == "4.1.1" and papers[0]["pdfs"][0].endswith("/AssemblyFiles/14/13/20261120/Documents/L4_1_1.pdf")
    assert "विद्युत अधिनियम" in papers[0]["text"]
    assert len({p["row"] for p in papers}) == len(papers)          # rows are the record ids: no duplicates


def test_debate_pdf_once():
    assert crawl.parse_pdf_links(page("hp-debate.html")) == ["https://cms.neva.gov.in/NeVA/HPVS/FileStructures//AssemblyFiles/14/13/20261120/8.pdf"]
    assert crawl.parse_pdf_links(page("bla-debate-none.html")) == []


def test_question_type_codes():
    assert [crawl.qtype_code(c) for c in ("Starred Questions", "UnStarred Questions", "Short Notice Questions", "")] == ["S", "U", "SN", "X"]


def test_bucket_path_and_pdf_links():
    u = "https://cms.neva.gov.in/NeVA/HPVS/FileStructures//PaperLaid/14/13/Signed/14_13_S_35818_V1_signed.pdf"
    assert crawl.bucket_path(u) == "pdf/HPVS/FileStructures/PaperLaid/14/13/Signed/14_13_S_35818_V1_signed.pdf"
    assert crawl.bucket_path("https://cms.neva.gov.in/NeVA/BR/a b/../x(1).pdf") == "pdf/BR/a_b/x_1_.pdf"
    rows = [("q1", {"kind": "question", "pdf": u, "pdf_regional": None}),
            ("p1", {"kind": "paper", "pdfs": [u, "https://cms.neva.gov.in/NeVA/HPVS/x.pdf"]}),
            ("d1", {"kind": "debate", "pdf": "https://cms.neva.gov.in/NeVA/HPVS/8.pdf"}), ("s", {"kind": "sitting"})]
    assert [(k, r) for _, k, r in crawl.pdf_links(rows)] == [("question", "q1"), ("paper", "p1"), ("debate", "d1")]


def test_session_order_newest_first():
    import discover
    s = [[1957, 6, "Territorial Council"], [13, 9, "a"], [14, 12, "b"], [14, 13, "c"], [12, 1, "d"]]
    assert discover.order(s) == [[14, 13, "c"], [14, 12, "b"], [13, 9, "a"], [12, 1, "d"], [1957, 6, "Territorial Council"]]
    # Assam lists session 14-2 twice, with two names: one queue item, so one entry
    assert discover.order([[14, 2, "Budget Session (2019)"], [14, 2, "February Session 2019"]]) == [[14, 2, "Budget Session (2019)"]]



def test_a_table_inside_a_question_stays_in_its_text():
    qs = crawl.parse_questions(page("as-questions-nested.html"))
    assert [q["number"] for q in qs] == [41, 40]                   # not the rows of the inner table
    q = qs[1]
    assert q["members"] == ["Abdur Rahim Ahmed"] and q["department"] == "Election" and q["type"] == "UNSTARRED"
    assert "মৃত্যু-ৰ বাবে কর্তন" in q["question_text"] and q["question_text"].endswith("কৰিবনে?")


def test_record_ids_are_unique_when_row_labels_repeat(monkeypatch):
    # Haryana writes the mover in the first cell ("A MINISTER"), Rajasthan repeats "1" under each heading or leaves it empty.
    rep = "<table>" + "".join(f"<tr><td>{r}</td><td>item {k}</td></tr>" for k, r in enumerate(["A MINISTER", "A MINISTER", "", "3"])) + "</table>"
    pages = {"/Home/DigitalLibrarySearchList": page("hp-questions.html"), "/Business/FetchDataListLobBySearch": rep,
             "/Business/FetchDataListPapersToBeLaidBySearch": rep, "/Business/FetchDataListVerbatimDebatesBySearch": page("hp-debate.html")}
    monkeypatch.setattr(crawl, "get", lambda hub, s, url, params=None, optional=False: pages[url.split(".gov.in")[1]])
    out = crawl.sitting_records(None, None, "hrla", 15, 8, 410, "16/Nov/2026")
    ids = [rid for rid, _ in out]
    assert len(ids) == len(set(ids))
    assert [rid for rid, d in out if d["kind"] == "business"] == [f"hrla/15/8/410/business/{k}" for k in range(4)]
    assert [d["row"] for _, d in out if d["kind"] == "paper"] == ["A MINISTER", "A MINISTER", "", "3"]
    assert out[-1] == ("hrla/15/8/410", {**out[-1][1], "kind": "sitting", "date": "2026-11-16"})


def test_bill_list():
    bills = crawl.parse_table(page("hpvs-bills-14.html"))
    assert len(bills) == 45
    b = bills[0]
    assert b["cells"]["Bill Number"] == "9 of 2026" and b["cells"]["Act No"] == "15 of 2026"
    assert b["cells"]["Title"].startswith("The Himachal Pradesh State Farmer")
    assert len(b["pdfs"]) == 3 and all(u.startswith("https://cms.neva.gov.in/") for u in b["pdfs"])


def test_extra_records_ids(monkeypatch):
    """Bills get the bill number in the id (the list is newest first); committee reports the PDF name."""
    answers = {"/Bill": "HouseCode = 'HP'; IsBicameral = 'False';", "/Bill/FetchDataListBillsBySearch": page("hpvs-bills-14.html"),
               "/Committee/FetchCommitteeReport": page("bla-committee-reports-4.html")}
    monkeypatch.setattr(crawl, "english", lambda hub, s, house: None)
    monkeypatch.setattr(crawl, "get", lambda hub, s, url, params=None, optional=False:
                        answers.get(url.split(".gov.in")[1]) if not params or params.get("category", 4) == 4 else None)
    recs = crawl.extra_records(None, None, {"house": "hpvs", "assemblies": [14]})
    ids = [r for r, _ in recs]
    assert len(ids) == len(set(ids)) == 45 + 20
    assert "hpvs/14/bill/9_of_2026" in ids
    rep = [d for _, d in recs if d["kind"] == "committee_report"]
    assert len(rep) == 20 and all(d["category"] == 4 and d["pdfs"] for d in rep)
    assert {k for _, k, _ in crawl.pdf_links(recs)} == {"bill", "committee_report"}
