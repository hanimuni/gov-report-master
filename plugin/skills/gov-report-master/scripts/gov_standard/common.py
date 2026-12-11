"""분석 스크립트 공용: 목록 읽기, 중복 처리, 문단 단위 글 읽기."""
import csv
import json
from pathlib import Path

SKILL = Path(__file__).resolve().parents[2]  # skills/gov-report-master
ROOT = SKILL / "assets" / "reference-reports"  # 원본 보고서(로컬 전용, git 제외)
EV = ROOT / "_evidence"  # 실측 근거(로컬 전용, git 제외)
STD = SKILL / "profiles" / "standard"  # 표준 기준 파일

# 같은 보고서가 두 기관에 있으면 주관 기관 쪽만 표를 받는다(DESIGN.md 2절). 뺀 쪽 경로.
DROP = {
    "국토교통부/2026-08-28_정책보고_청년 성장단계별 종합투자 추진전략.pdf": "기획예산처 사본과 바이트 동일",
    "국토교통부/2026-12-07_정책보고_지역관광으로 완성하는 방한객 3천만 시대(제12차 국가관광전략회의).pdf": "문화체육관광부 사본과 바이트 동일",
    "국토교통부/2026-12-02_정책보고_전기차 산업 경쟁력 강화방안.hwpx": "재정경제부 사본과 본문 대부분 동일(문단 유사도 0.86, 관계부처 합동)",
}


def index() -> list[dict]:
    return list(csv.DictReader(open(ROOT / "INDEX.csv", encoding="utf-8-sig")))


def kept() -> list[dict]:
    return [r for r in index() if r["경로"] not in DROP]


def is_detail(row: dict) -> bool:
    return row["분석층위"].startswith("세부기준")


def zone(p: dict) -> str:
    """문단 구역: 도형(글상자·그림 안) / 본문 / 상자(1칸 표) / 표."""
    if p.get("in_shape"):
        return "도형"
    return "본문" if p["tbl_depth"] == 0 else ("상자" if p["tbl_rows"] <= 1 and p["tbl_cols"] <= 1 else "표")


def paragraphs(path: str, fmt: str):
    """문단 단위로 (cls, text, zone) 를 낸다. PDF 는 줄을 이어 붙여 문단을 근사한다."""
    if fmt == "hwpx":
        for p in _jsonl("hwpx_paras.jsonl").get(path, []):
            yield p["cls"], p["text"].strip(), zone(p)
        return
    buf = None
    for ln in _jsonl("pdf_lines.jsonl").get(path, []):
        if ln["cls"] not in ("기타", "괄호") or buf is None:
            if buf:
                yield buf
            buf = [ln["cls"], ln["text"], "본문"]
        else:
            buf[1] += ("" if buf[1].endswith("-") else " ") + ln["text"]
    if buf:
        yield buf


_cache: dict = {}


def _jsonl(name: str) -> dict:
    if name not in _cache:
        d: dict = {}
        for line in open(EV / name, encoding="utf-8"):
            p = json.loads(line)
            d.setdefault(p["경로"], []).append(p)
        _cache[name] = d
    return _cache[name]
