import json

import ocr_vm


def test_place_of_each_record_kind():
    assert ocr_vm.place("hpvs/13/9/1861/q/S2580") == ("hpvs", "13-9", "1861")
    assert ocr_vm.place("hpvs/14/bill/9_of_2026") == ("hpvs", "-", None)
    assert ocr_vm.place("bla/committee_report/4/x_pdf") == ("bla", "-", None)
    assert ocr_vm.lang("odisha") == "ori+eng" and ocr_vm.lang("mgla") == "eng"


def test_results_skip_errors_and_a_cut_line(tmp_path):
    (tmp_path / "text.jsonl").write_text(json.dumps({"sha256": "a", "text": "x"}) + "\n" + json.dumps({"sha256": "b", "error": "download"}) + "\n" + '{"sha256": "c", "te')
    assert [r["sha256"] for r in ocr_vm.results(tmp_path)] == ["a"]
