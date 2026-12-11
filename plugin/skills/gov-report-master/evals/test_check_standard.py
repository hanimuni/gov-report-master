"""정부 보고서 표준 검사기 회귀 테스트: python -X utf8 -m unittest discover -s evals -p test_check_standard.py

- 측정 함수(기호 분류·기호 앞뒤 공백)는 늘 돈다.
- kordoc 생성 시험본(evals/fixtures, 부처 원문 아님)은 □ 17pt 때문에 FAIL 이어야 한다.
- 실제 부처 보고서 검사는 원본이 로컬에 있을 때만 돈다(assets/reference-reports 는 git 제외).
"""
import importlib.util
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "gov_standard"))
spec = importlib.util.spec_from_file_location("check_standard", ROOT / "scripts" / "check_standard.py")
cs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cs)
from measure_hwpx import marker_class, spacing_marks  # noqa: E402

TRIAL = ROOT / "evals" / "fixtures" / "kordoc_generate_trial.hwpx"
REPORTS = ROOT / "assets" / "reference-reports"
BEST = REPORTS / "기획예산처" / "2026-04-06_정책보고_제5차 협동조합 기본계획(26~28).hwpx"


def fails(res):
    return [x["rule"] for x in res if x["result"] == "FAIL"]


class GovStandardCheck(unittest.TestCase):
    def test_marker_and_spacing(self):
        self.assertEqual(marker_class(" ㅇ (현황) 겸직")[1], "○")
        self.assertEqual(marker_class(" ᄋ 본문")[1], "○")
        self.assertEqual(marker_class("   ")[1], "빈줄")
        self.assertEqual(spacing_marks(" ㅇ (현황) 겸직", "○"), (" ", " "))
        self.assertEqual(spacing_marks("   - 세부", "-"), ("   ", " "))

    def test_kordoc_trial_is_caught(self):
        res = cs.check(TRIAL)
        self.assertTrue(any("L3" in r and "크기" in r for r in fails(res)), fails(res))
        warn = [x["rule"] for x in res if x["result"] == "WARN"]
        self.assertTrue(any(r.startswith("M2") for r in warn), warn)  # 기호 뒤 탭

    def test_no_switch_margin_is_hwpunit(self):
        # kordoc 은 문단 여백을 한 벌(hp:switch 없음)로 쓰고, 한/글은 그 값을 pt×100 으로 읽는다
        # (2026-12-11 한/글 재저장 확인: -2205 → case -2205 / default -4410 = 22.05pt)
        _, paras = cs.measure(TRIAL)
        circ = [p for p in paras if p["cls"] == "○" and p.get("tbl_depth", 0) == 0]
        self.assertEqual(circ[0]["indent"], -22.1)
        self.assertEqual(circ[0]["left"], 7.5)

    @unittest.skipUnless(BEST.exists(), "부처 원본 보고서가 로컬에 없음(git 제외 자료)")
    def test_real_best_report_passes(self):
        res = cs.check(BEST)
        self.assertEqual(fails(res), [])
        rules = [x["rule"] for x in res]
        self.assertTrue(any(r.startswith("O1") for r in rules))


if __name__ == "__main__":
    unittest.main()
