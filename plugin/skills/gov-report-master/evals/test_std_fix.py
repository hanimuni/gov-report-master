"""표준 보정기 회귀 테스트: python -X utf8 -m unittest discover -s evals -p test_std_fix.py

kordoc 생성본 두 가지(보고서 프리셋 시험본, 개조식 프리셋 시험본 — 둘 다 부처 원문 아님)를
보정한 뒤 표준 검사기(check_standard)로 확인한다.
"""
import importlib.util
import re
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "scripts" / "gov_standard"))


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


cs = load("check_standard")
sf = load("std_fix")
from measure_hwpx import measure  # noqa: E402

FIX = ROOT / "evals" / "fixtures"
TRIAL = FIX / "kordoc_generate_trial.hwpx"      # 보고서 프리셋: 장 제목이 일반 문단
LEVELS = FIX / "kordoc_gaejosik_levels.hwpx"    # 개조식 프리셋: 장 제목이 1×3 표, -·*·※ 포함
MARKS = r"□○ㅇᄋ◦❍\-*※"


def results(path):
    return {x["rule"]: x["result"] for x in cs.check(path)}


def body_text(path):
    """기호·공백을 뺀 맨 위 본문 글(장 제목 제외: 띠로 옮겨 간다) — 보정 전후 같아야 한다."""
    _, paras = measure(path)
    return "".join(re.sub(r"[\s" + MARKS + "]", "", p["text"]) for p in paras
                   if p["cls"] not in ("빈줄", "개체", "장") and p.get("tbl_depth", 0) == 0)


def header_ok(path):
    h = zipfile.ZipFile(path).read("Contents/header.xml").decode("utf-8")
    for box, item in (("charProperties", "charPr"), ("paraProperties", "paraPr"), ("borderFills", "borderFill")):
        cnt = int(re.search(r"<hh:%s itemCnt=\"(\d+)\"" % box, h).group(1))
        ids = [int(x) for x in re.findall(r"<hh:%s id=\"(\d+)\"" % item, h)]
        if len(ids) != cnt or ids != list(range(ids[0], ids[0] + cnt)):
            return f"{box}: itemCnt {cnt}, ids {ids[:3]}…{ids[-3:]}"
    return ""


class StdFix(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.out = {}
        for src in (TRIAL, LEVELS):
            dst = Path(cls.tmp.name) / src.name
            sf.fix(src, dst)
            cls.out[src.name] = dst

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def assertPass(self, res, rule_prefix):
        hits = {k: v for k, v in res.items() if k.startswith(rule_prefix)}
        self.assertTrue(hits, f"규칙 없음: {rule_prefix}")
        self.assertTrue(all(v == "PASS" for v in hits.values()), hits)

    def test_trial_fixed(self):
        res = results(self.out[TRIAL.name])
        self.assertEqual([k for k, v in res.items() if v == "FAIL"], [])
        for rule in ("P2", "T L1 장 제목 글꼴", "T L3", "T L4 본문 내어쓰기", "M1", "M2",
                     "B1 빈 줄 장→□", "B1 빈 줄 □→○", "B1 빈 줄 ○→□", "D1", "O1"):
            self.assertPass(res, rule)

    def test_gaejosik_fixed(self):
        res = results(self.out[LEVELS.name])
        self.assertEqual([k for k, v in res.items() if v == "FAIL"], [])
        for rule in ("P2", "M2", "O1"):
            self.assertPass(res, rule)
        _, paras = measure(self.out[LEVELS.name])
        body = [p for p in paras if p["cls"] in ("□", "○", "-", "*", "※") and p.get("tbl_depth", 0) == 0]
        lead = {"□": "", "○": " ", "-": "   ", "*": "     ", "※": "     "}
        for p in body:
            self.assertEqual(p["lead"], lead[p["cls"]], p["text"])
            self.assertEqual(p["after"], " ", p["text"])
        self.assertTrue(all(p["text"].lstrip().startswith("ㅇ") for p in body if p["cls"] == "○"))
        size = {"□": 15, "○": 15, "-": 15, "*": 12, "※": 12}
        indent = {"□": -22, "○": -30, "-": -34.5, "*": -35, "※": -33.5}
        for p in body:
            self.assertEqual(p["size"], size[p["cls"]], p["text"])
            self.assertEqual(p["indent"], indent[p["cls"]], p["text"])
            self.assertEqual(p["left"], 0, p["text"])
        boxes = [p for p in body if p["cls"] == "□"]
        self.assertTrue(boxes and all(p["bold"] for p in boxes), [(p["text"], p["bold"]) for p in boxes])
        chapters = [p for p in paras if p["cls"] == "장" and p.get("tbl_depth") == 1 and p["text"].startswith(("Ⅰ.", "Ⅱ."))]
        self.assertEqual([p["text"] for p in chapters][-2:], ["Ⅰ. 추진 배경", "Ⅱ. 추진 과제"])

    def test_blank_sizes(self):
        _, paras = measure(self.out[LEVELS.name])
        seq = [p for p in paras if p.get("tbl_depth", 0) == 0]
        got = []
        for i, p in enumerate(seq):
            if p["cls"] == "빈줄" and 0 < i < len(seq) - 1 and seq[i + 1]["cls"] in ("□", "○", "-", "*", "※"):
                got.append((seq[i - 1]["cls"], seq[i + 1]["cls"], p["size"]))
        self.assertGreaterEqual(len(got), 8, got)
        want = {("개체", "□"): 10, ("○", "-"): 6, ("-", "*"): 3, ("*", "○"): 8, ("○", "※"): 3, ("□", "○"): 6, ("-", "-"): 6}
        for a, b, s in got:
            if (a, b) in want:
                self.assertEqual(s, want[(a, b)], (a, b))

    def test_heading_table_without_numeral_is_not_chapter(self):
        tc = '<hp:tc name="{}"><hp:subList><hp:p><hp:run><hp:t>{}</hp:t></hp:run></hp:p></hp:subList></hp:tc>'
        para = '<hp:p paraPrIDRef="1"><hp:run><hp:tbl>{}{}</hp:tbl></hp:run></hp:p>'
        self.assertEqual(sf.classify(para.format(tc.format("", "Ⅲ"), tc.format("__kordoc_h2", " 붙임"))), "장")
        self.assertEqual(sf.classify(para.format(tc.format("", "1"), tc.format("__kordoc_h2", " 중제목"))), "개체")
        self.assertEqual(sf.classify(para.format(tc.format("__kordoc_h2", " 붙임 1"), "")), "개체")

    def test_text_preserved(self):
        for src in (TRIAL, LEVELS):
            self.assertEqual(body_text(src), body_text(self.out[src.name]), src.name)

    def test_header_ids_contiguous(self):
        for dst in self.out.values():
            self.assertEqual(header_ok(dst), "", dst.name)

    def test_idempotent(self):
        for name, dst in self.out.items():
            again = Path(self.tmp.name) / ("again_" + name)
            sf.fix(dst, again)
            a = zipfile.ZipFile(dst).read("Contents/section0.xml")
            b = zipfile.ZipFile(again).read("Contents/section0.xml")
            self.assertEqual(a.count(b"<hp:p "), b.count(b"<hp:p "), name)
            self.assertEqual(a.count(b"__std_band"), b.count(b"__std_band"), name)

    def test_zip_layout(self):
        for dst in self.out.values():
            z = zipfile.ZipFile(dst)
            first = z.infolist()[0]
            self.assertEqual(first.filename, "mimetype")
            self.assertEqual(first.compress_type, zipfile.ZIP_STORED)


if __name__ == "__main__":
    unittest.main()
