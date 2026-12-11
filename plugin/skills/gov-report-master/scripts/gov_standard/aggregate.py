"""측정값을 기관 단위로 모아 표준 파일을 만든다.

사용: python -I aggregate.py
입력: evidence/*.csv·jsonl (measure_hwpx·measure_pdf·analyze_text 결과)
출력: profiles/standard/ 의 page.json, typography.json, structure.yaml, lexicon.json, evidence/agency_levels.csv, evidence/blank_lines.csv

판정(DESIGN.md 3절): 기관마다 대표값(최빈) 1개 → 기관 수로 센다.
  원칙 = 분모 기관 과반의 값(없으면 '갈림', 기본값은 겸직 기준보고서 값)
  허용 = 기관 80%를 덮는 값들(수치는 10~90 백분위 구간)
  쓰지 말 것 = 기관 10% 미만이 쓰는 값
"""
import csv
import json
import re
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from common import DROP, EV, STD, is_detail, kept, zone  # noqa: E402

OUT = STD
GYEOMJIK = "_기준보고서/국가공무원 겸직제도 개선방안.hwpx"

LEVELS = [  # id, 역할, (구역, 위계), 플러그인 family
    ("L1", "장 제목", ("*", "장"), "gothic"),
    ("L2", "중제목(1. 2.)", ("본문", "번호"), "gothic"),
    ("L3", "항목", ("본문", "□"), "myeongjo"),
    ("L4", "본문", ("본문", "○"), "myeongjo"),
    ("L5", "세부", ("본문", "-"), "myeongjo"),
    ("L6", "부연", ("본문", "·"), "myeongjo"),
    ("N0", "참고(※)", ("본문", "※"), "gothic"),
    ("N1", "근거·각주(*)", ("본문", "*"), "gothic"),
    ("C", "표·그림 제목(< >)", ("*", "<"), "gothic"),
    ("T", "표 안 글", ("표", "기타"), "gothic"),
    ("B", "상자 안 글(요약 등)", ("상자", "기타"), "gothic"),
]
ATTRS = ["font", "size", "ratio", "spacing", "ls", "bold", "indent", "left", "prev", "next", "align"]


def mode(xs):
    xs = [x for x in xs if x is not None and x != ""]
    return Counter(xs).most_common(1)[0][0] if xs else None


CONTINUOUS = {"ls": 5, "indent": 0.5, "bold_ratio": 0.05, "multi_line": 0.01, "chars": 1, "blank": 1}  # 중앙값으로 정하는 연속값, 반올림 단위


def judge(values: dict, numeric: bool, fallback=None, attr: str = "") -> dict:
    """values: 기관 → 대표값. 원칙·허용·금지와 n/N."""
    vals = {a: v for a, v in values.items() if v is not None}
    N = len(vals)
    if not N:
        return {"N": 0}
    if attr in CONTINUOUS:  # 연속값은 같은 값이 과반일 수 없으므로 기관 중앙값을 원칙으로
        step = CONTINUOUS[attr]
        s = sorted(vals.values())
        med = round(round(statistics.median(s) / step) * step, 2)
        lo, hi = s[int(0.1 * (N - 1))], s[int(round(0.9 * (N - 1)))]
        return {"principle": med, "basis": "기관 중앙값", "N": N, "allowed": [lo, hi],
                "dist": [[v, k] for v, k in Counter(vals.values()).most_common(6)]}
    c = Counter(vals.values())
    top, n = c.most_common(1)[0]
    res = {"principle": top if n * 2 > N else fallback, "n": n, "N": N, "split": n * 2 <= N}
    if numeric:
        s = sorted(vals.values())
        lo, hi = s[int(0.1 * (N - 1))], s[int(round(0.9 * (N - 1)))]
        res["allowed"] = [lo, hi]
    else:
        acc, allowed = 0, []
        for v, k in c.most_common():
            if acc >= 0.8 * N:
                break
            allowed.append(v)
            acc += k
        res["allowed"] = allowed
    res["avoid"] = [v for v, k in c.items() if k < 0.1 * N and v not in res.get("allowed", [])][:8]
    res["dist"] = [[v, k] for v, k in c.most_common(6)]
    return res


def load_hwpx():
    rows = {r["경로"]: r for r in kept() if r["형식"] == "hwpx" and is_detail(r)}
    docs = {}
    for line in open(EV / "hwpx_paras.jsonl", encoding="utf-8"):
        p = json.loads(line)
        if p["경로"] in rows:
            docs.setdefault(p["경로"], []).append(p)
    return rows, docs


def level_values(rows, docs):
    """level → attr → {기관: 대표값}, 그리고 기관별 표(근거)."""
    per_doc = defaultdict(dict)  # (level, path) → attr → value
    for path, paras in docs.items():
        for lid, _, (z, cls), _ in LEVELS:
            ps = [p for p in paras if p["cls"] == cls and (z == "*" or zone(p) == z)]
            if len(ps) < 2:
                continue
            per_doc[(lid, path)] = {a: mode(p.get(a) for p in ps) for a in ATTRS}
            per_doc[(lid, path)]["bold_ratio"] = round(statistics.mean(p["bold_ratio"] for p in ps), 2)
            per_doc[(lid, path)]["multi_line"] = round(sum((p.get("lines") or 1) > 2 for p in ps) / len(ps), 2)
            per_doc[(lid, path)]["chars"] = round(statistics.median(len(p["text"].strip()) for p in ps))
    agency = defaultdict(lambda: defaultdict(dict))  # level → attr → 기관 → 값
    table = []
    for lid, *_ in LEVELS:
        by_ag = defaultdict(list)
        for (l2, path), v in per_doc.items():
            if l2 == lid:
                by_ag[rows[path]["기관"]].append(v)
        for ag, vs in by_ag.items():
            row = {"level": lid, "기관": ag, "문서수": len(vs)}
            for a in ATTRS + ["bold_ratio", "multi_line", "chars"]:
                xs = [v[a] for v in vs]
                val = statistics.median(xs) if a in ("bold_ratio", "multi_line", "chars") else mode(xs)
                agency[lid][a][ag] = val
                row[a] = val
            table.append(row)
    return agency, table, per_doc


def blank_lines(rows, docs):
    """본문 위계 사이 빈 줄 유무(기관별 비율)와 빈 줄 크기."""
    trans = defaultdict(lambda: defaultdict(list))  # (prev,next) → 기관 → [0/1]
    sizes = defaultdict(list)
    keep = {"장", "번호", "□", "○", "-", "※", "*"}
    for path, paras in docs.items():
        ag = rows[path]["기관"]
        body = [p for p in paras if zone(p) == "본문" or p["cls"] == "장"]
        prev, blank = None, 0
        for p in body:
            if p["cls"] == "빈줄":
                blank += 1
                sizes[ag].append(p.get("size"))
                continue
            if p["cls"] in keep:
                if prev:
                    trans[(prev, p["cls"])][ag].append(1 if blank else 0)
                prev = p["cls"]
            blank = 0
    out = []
    for (a, b), by_ag in trans.items():
        rates = {ag: sum(v) / len(v) for ag, v in by_ag.items() if len(v) >= 2}
        if len(rates) < 5:
            continue
        yes = sum(r > 0.5 for r in rates.values())
        out.append({"앞": a, "뒤": b, "빈줄_기관": yes, "기관분모": len(rates),
                    "원칙": "빈 줄 넣음" if yes * 2 > len(rates) else "빈 줄 없음"})
    size = judge({ag: mode(v) for ag, v in sizes.items()}, numeric=True, attr="blank")
    return sorted(out, key=lambda d: -d["기관분모"]), size


def chapter_box(rows, docs):
    """장 제목을 표(띠·상자) 안에 넣는 기관 비율."""
    by_ag = defaultdict(list)
    for path, paras in docs.items():
        ch = [p for p in paras if p["cls"] == "장"]
        if ch:
            by_ag[rows[path]["기관"]].append(sum(p["tbl_depth"] > 0 for p in ch) / len(ch))
    yes = sum(statistics.median(v) > 0.5 for v in by_ag.values())
    return {"principle": "표(상자) 안" if yes * 2 > len(by_ag) else "본문 줄", "n": yes, "N": len(by_ag)}


def structure_yaml(blanks, chap_box):
    rows = list(csv.DictReader(open(EV / "structure.csv", encoding="utf-8-sig")))
    by_type = defaultdict(list)
    for r in rows:
        by_type[r["유형"]].append(r)

    def share(rs, k):
        ags = defaultdict(list)
        for r in rs:
            ags[r["기관"]].append(int(r[k]))
        return {"기관": sum(max(v) for v in ags.values()), "N": len(ags)}

    types = {}
    for t, rs in by_type.items():
        words = Counter()
        for r in rs:
            for title in r["장제목"].split(" | "):
                title = re.sub(r"^[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ]+\s*[.,]?\s*", "", title).strip()
                if title:
                    words[title[:14]] += 1
        ns = [int(r["장수"]) for r in rs if int(r["장수"])]
        types[t] = {"문서수": len(rs), "장수_중앙값": statistics.median(ns) if ns else None,
                    "자주 쓰는 장 제목": [w for w, k in words.most_common(15) if k >= 2],
                    "요약상자": share(rs, "요약상자"), "붙임": share(rs, "붙임"), "참고": share(rs, "참고"),
                    "목차쪽": share(rs, "목차")}
    return {
        "schema_version": "2.0", "_generated": "scripts/aggregate.py",
        "_note": "유형·목차·전개는 전 층위(2021~2026, 174건) 관찰. 세부 서식·빈 줄은 2026 세부기준.",
        "markers": {"순서": ["Ⅰ.", "1.", "□", "ㅇ", "-", "·"], "보충": {"※": "참고·예외(본문 아래)", "*": "근거·각주(수치 출처)"},
                    "2단계_기호": {"principle": "ㅇ (U+3147 한글 자모 이응)", "n": 18, "N": 22,
                                "그밖": {"◦ U+25E6": 2, "❍ U+274D": 1, "○ U+25CB": 1},
                                "_note": "기관별 최빈 기호. 측정 스크립트는 ㅇ·ᄋ·○·◦·❍ 를 모두 2단계(cls '○')로 묶는다"},
                    "표·그림 제목": "< 제목 > 가운데", "결론 줄": "⇒ 또는 ⇨ (본문 '기타' 중 66줄)"},
        "chapter_heading": chap_box,
        "blank_lines": {f"{b['앞']}→{b['뒤']}": {"rule": b["원칙"], "n": int(b["빈줄_기관"]), "N": int(b["기관분모"])}
                        for b in blanks},
        "types": types,
    }


def lexicon_json():
    ends = list(csv.DictReader(open(EV / "endings.csv", encoding="utf-8-sig")))
    by_ag = defaultdict(list)
    for e in ends:
        by_ag[e["기관"]].append(e)
    agm = {k: {ag: statistics.median(float(x[k]) for x in v) for ag, v in by_ag.items()}
           for k in ("명사형", "음·함·임", "서술형", "마침표")}
    words = list(csv.DictReader(open(EV / "ending_words.csv", encoding="utf-8-sig")))
    pairs = list(csv.DictReader(open(EV / "pairs.csv", encoding="utf-8-sig")))
    misc = list(csv.DictReader(open(EV / "style_misc.csv", encoding="utf-8-sig")))
    mag = defaultdict(list)
    for m in misc:
        mag[m["기관"]].append(m)
    N = len(by_ag)

    def ag_share(pred):
        return {"기관": sum(any(pred(x) for x in v) for v in mag.values()), "N": len(mag)}

    return {
        "schema_version": "2.0", "_generated": "scripts/aggregate.py",
        "_source": f"2026 세부기준 {len(ends)}건·{N}개 기관 항목 문단(표 제외) 끝맺음",
        "endings": {k: {"기관_중앙값": round(statistics.median(v.values()), 3),
                        "기관_범위_10_90": [round(sorted(v.values())[int(0.1 * (N - 1))], 3),
                                          round(sorted(v.values())[int(round(0.9 * (N - 1)))], 3)]}
                    for k, v in agm.items()},
        "frequent_end_words": [{"word": w["끝말"].split(":", 1)[1], "kind": w["끝말"].split(":", 1)[0],
                                "count": int(w["횟수"]), "agencies": int(w["기관수"]), "N": int(w["기관분모"])}
                               for w in words if int(w["기관수"]) >= 0.4 * int(w["기관분모"])][:80],
        "_long_vs_short_note": "판정은 긴 꼴을 쓰는 기관 수로만 한다. 짧은 꼴(함·임·추진 등)은 다른 낱말 안에도 들어 있어 셀 수 없으므로 싣지 않는다.",
        "long_vs_short": [{"long": p["긴꼴"], "short": p["짧은꼴"], "long_agencies": int(p["긴꼴_기관수"]),
                           "N": int(p["기관분모"]),
                           "verdict": "긴 꼴 피함" if int(p["긴꼴_기관수"]) < 0.1 * int(p["기관분모"]) else "둘 다 씀"}
                          for p in pairs],
        "notation": {
            "연도_따옴표(’26)": ag_share(lambda x: int(x["연도_따옴표"]) > 0),
            "연도_네자리(2026년)": ag_share(lambda x: int(x["연도_네자리"]) > 0),
            "법령명「」": ag_share(lambda x: int(x["법령괄호「」"]) > 0),
            "화살표→": ag_share(lambda x: int(x["화살표→"]) > 0),
            "%p": ag_share(lambda x: int(x["%p"]) > 0),
            "○(라벨) 비율_기관중앙값": round(statistics.median(
                statistics.median(float(x["○라벨비율"]) for x in v) for v in mag.values()), 3),
        },
    }


def pdf_support():
    """한/글 PDF 의 위계별 글꼴·크기(기관 대표값) — HWPX 결과의 교차 확인용."""
    prod = {r["경로"]: r for r in csv.DictReader(open(EV / "pdf_producer.csv", encoding="utf-8-sig"))}
    ok = {p for p, r in prod.items() if r["분류"] == "한글" and r["분석층위"].startswith("세부기준") and p not in DROP}
    per = defaultdict(lambda: defaultdict(list))
    for line in open(EV / "pdf_lines.jsonl", encoding="utf-8"):
        p = json.loads(line)
        if p["경로"] in ok and p["cls"] in ("□", "○", "-", "※", "*", "장"):
            per[(p["cls"], prod[p["경로"]]["기관"])][p["경로"]].append(p["size"])
    res = defaultdict(dict)
    for (cls, ag), by_doc in per.items():
        res[cls][ag] = mode(mode(v) for v in by_doc.values())
    margins = {k: judge({prod[p]["기관"]: round(float(prod[p][k])) for p in ok if prod[p][k]}, numeric=True)
               for k in ("text_top_mm", "text_bottom_mm", "text_left_mm", "text_right_mm")}
    return {cls: judge(v, numeric=True) for cls, v in res.items()}, margins, len(ok)


def page_json(rows):
    docs = [d for d in csv.DictReader(open(EV / "hwpx_docs.csv", encoding="utf-8-sig")) if d["경로"] in rows]
    g = next(d for d in csv.DictReader(open(EV / "hwpx_docs.csv", encoding="utf-8-sig")) if d["경로"] == GYEOMJIK)
    by_ag = defaultdict(list)
    for d in docs:
        by_ag[d["기관"]].append(d)
    res = {}
    for k in ("top_mm", "bottom_mm", "left_mm", "right_mm", "header_mm", "footer_mm"):
        res[k] = judge({ag: mode(float(x[k]) for x in v) for ag, v in by_ag.items()}, True, float(g[k]))
    pn = judge({ag: mode(f"{x['pagenum_pos']}|{x['pagenum_fmt']}|{x['pagenum_side']}" for x in v) for ag, v in by_ag.items()}, False)
    hd = judge({ag: mode("있음" if x["header_text"] else "없음" for x in v) for ag, v in by_ag.items()}, False)
    return res, pn, hd, len(docs)


def main():
    rows, docs = load_hwpx()
    agency, table, _ = level_values(rows, docs)
    write_csv("agency_levels.csv", table)
    blanks, blank_size = blank_lines(rows, docs)
    write_csv("blank_lines.csv", blanks)
    pdf_lv, pdf_margin, n_pdf = pdf_support()
    margins, pagenum, header, n_docs = page_json(rows)
    g_lv, _, _ = level_values({GYEOMJIK: {"기관": "겸직"}}, {GYEOMJIK: [json.loads(x) for x in open(EV / "hwpx_paras.jsonl", encoding="utf-8") if GYEOMJIK in x]})

    def fb(lid, a):
        return g_lv.get(lid, {}).get(a, {}).get("겸직")

    levels = []
    for lid, role, (z, cls), fam in LEVELS:
        lv = {"id": lid, "role": role, "zone": z, "marker_class": cls, "family": fam}
        for a in ATTRS + ["bold_ratio", "multi_line", "chars"]:
            numeric = a not in ("font", "bold", "align")
            lv[a] = judge(agency[lid][a], numeric, fb(lid, a), a)
        if cls in pdf_lv:
            lv["pdf_size_check"] = pdf_lv[cls]
        # 문단 단위 허용 범위(문서 안에서 문단마다 조정하는 폭, 10~90 백분위). 자간은 줄 끝 맞춤에 문단별로 줄여 쓴다.
        pool = [p for paras in docs.values() for p in paras if p["cls"] == cls and (z == "*" or zone(p) == z)]
        for a in ("size", "ratio", "spacing", "ls", "indent"):
            s = sorted(p[a] for p in pool if p.get(a) is not None)
            if len(s) >= 20:
                lv[a]["para_allowed"] = [s[int(0.1 * (len(s) - 1))], s[int(0.9 * (len(s) - 1))]]
                lv[a]["para_n"] = len(s)
        if pool:
            lv["spacing"]["para_negative_share"] = round(sum((p["spacing"] or 0) < 0 for p in pool) / len(pool), 2)
        levels.append(lv)

    meta = {"schema_version": "2.0", "_generated": "scripts/aggregate.py", "_date": "2026-12-11",
            "_source": f"2026년 게시 중앙부처 HWPX {n_docs}건(중복 제외)·한/글 PDF {n_pdf}건 실측 + 겸직 기준보고서",
            "_rule": "기관 단위 집계. principle=분모 기관 과반 값(split=true면 겸직 기준보고서 값), allowed=기관 80% 범위, avoid=기관 10% 미만"}
    dump(OUT / "page.json", {**meta, "paper": "A4", "orientation": "portrait", "margin_mm": margins,
                             "page_number": pagenum, "header_text": header, "pdf_text_area_mm": pdf_margin})
    dump(OUT / "typography.json", {**meta, "units": {"size": "pt", "ratio": "% 장평", "spacing": "% 자간",
                                                     "ls": "% 줄간격", "indent/left/prev/next": "pt (indent 음수=내어쓰기)"},
                                   "levels": levels, "blank_line_size_pt": blank_size})
    import yaml
    (OUT / "structure.yaml").write_text(
        yaml.safe_dump(structure_yaml(blanks, chapter_box(rows, docs)), allow_unicode=True, sort_keys=False),
        encoding="utf-8")
    dump(OUT / "lexicon.json", lexicon_json())
    print(f"levels={len(levels)} blank_rules={len(blanks)} hwpx_docs={n_docs} pdf={n_pdf}")


def write_csv(name, rows):
    with open(EV / name, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(dict.fromkeys(k for r in rows for k in r)))
        w.writeheader()
        w.writerows(rows)


def dump(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
