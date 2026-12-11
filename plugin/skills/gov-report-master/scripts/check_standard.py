"""HWPX 보고서가 정부 보고서 표준(STANDARD.md)에 맞는지 검사한다.

사용:
  python -I check_standard.py <파일.hwpx> [--json]
  python -I check_standard.py --batch     # 2026 세부기준 실제 보고서 전체 통과율(검사기 보정·견본 선정용)
기준: profiles/standard/ (references/17-gov-standard.md). 판정: FAIL 은 고친다, WARN 은 사유가 있으면 둔다. 끝 코드 0=FAIL 없음, 1=FAIL 있음.
"""
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "gov_standard"))
from measure_hwpx import measure  # noqa: E402
from common import EV, STD  # noqa: E402

PAGE = json.loads((STD / "page.json").read_text(encoding="utf-8"))
TYPO = json.loads((STD / "typography.json").read_text(encoding="utf-8"))
LEX = json.loads((STD / "lexicon.json").read_text(encoding="utf-8"))
MYEONGJO = {"함초롬바탕", "휴먼명조"}
MAX_OFF = 0.25  # 위계 문단의 25% 넘게 벗어나면 FAIL (가운데 정렬 배너 등 예외 몇 개는 허용)
CHECK_LEVELS = {"L1", "L3", "L4", "L5", "N0", "N1", "C", "T"}
BLANK_RULES = [("장", "□"), ("□", "○"), ("○", "○"), ("○", "*"), ("*", "○"), ("○", "□")]


from common import zone  # noqa: E402  (도형 안 글은 본문에서 뺀다)


def in_range(v, rng, tol=0.0):
    return v is not None and rng[0] - tol <= v <= rng[1] + tol


def check(path: Path) -> list[dict]:
    doc, paras = measure(path)
    res = []

    def add(rule, ok, detail, sev="FAIL"):
        res.append({"rule": rule, "result": "PASS" if ok else sev, "detail": detail})

    # 1. 쪽
    add("P1 A4 세로", doc["width_mm"] == 210 and doc["height_mm"] == 297, f"{doc['width_mm']}x{doc['height_mm']}")
    for k in ("top_mm", "bottom_mm", "left_mm", "right_mm", "header_mm", "footer_mm"):
        rng = PAGE["margin_mm"][k]["allowed"]
        add(f"P2 여백 {k}", in_range(doc[k], rng), f"{doc[k]} (허용 {rng})", "WARN")
    add("P3 쪽 번호 아래 가운데 - n -", doc["pagenum_pos"] == "BOTTOM_CENTER" and doc["pagenum_side"] == "-",
        f"{doc['pagenum_pos']} {doc['pagenum_side']}")

    # 2. 위계 서식
    for lv in TYPO["levels"]:
        if lv["id"] not in CHECK_LEVELS:
            continue
        ps = [p for p in paras if p["cls"] == lv["marker_class"] and (lv["zone"] == "*" or zone(p) == lv["zone"])]
        if len(ps) < 3:
            continue
        name = f"{lv['id']} {lv['role']}"
        fonts = set(lv["font"]["allowed"]) | (MYEONGJO if lv["family"] == "myeongjo" else set())

        def rng(a, lv=lv):  # 문단 단위 허용 폭과 기관 허용 범위를 합친다
            lo, hi = lv[a]["allowed"]
            plo, phi = lv[a].get("para_allowed", [lo, hi])
            return [min(lo, plo), max(hi, phi)]

        checks = {
            "글꼴": lambda p: p["font"] in fonts,
            "크기": lambda p: in_range(p["size"], rng("size"), 0.5),
            "장평": lambda p: in_range(p["ratio"], rng("ratio")),
            "자간": lambda p: in_range(p["spacing"], rng("spacing"), 1),
            "줄간격": lambda p: in_range(p["ls"], rng("ls"), 5),
        }
        if lv["id"] in ("L3", "L4", "L5", "N0", "N1"):  # 내어쓰기 위계
            checks["내어쓰기"] = lambda p: in_range(p["indent"], rng("indent"), 3)
        if lv["bold"].get("principle") is False and lv["bold"]["n"] / lv["bold"]["N"] >= 0.9:
            checks["굵게 안 함"] = lambda p: not p["bold"]
        for label, fn in checks.items():
            off = [p for p in ps if not fn(p)]
            # 본문 위계(□○-*※)의 글꼴·크기·장평·자간만 FAIL. 장 제목(목차 줄 섞임)·표·캡션은 WARN.
            sev = "FAIL" if label in ("글꼴", "크기", "장평", "자간") and lv["id"] in ("L3", "L4", "L5", "N0", "N1") else "WARN"
            sample = off[0] if off else None
            detail = f"벗어남 {len(off)}/{len(ps)}"
            if sample:
                detail += f" 예: {sample['text'].strip()[:20]!r} {sample.get(KEY[label])}"
            add(f"T {name} {label}", len(off) / len(ps) <= MAX_OFF, detail, sev)

    # 3. 빈 줄과 문단 간격
    body = [p for p in paras if zone(p) == "본문" or p["cls"] == "장"]
    trans, prev, blank = {}, None, 0
    for p in body:
        if p["cls"] == "빈줄":
            blank += 1
            continue
        if prev:
            trans.setdefault((prev, p["cls"]), []).append(bool(blank))
        prev, blank = p["cls"], 0
    for a, b in BLANK_RULES:
        v = trans.get((a, b), [])
        if len(v) >= 3:
            add(f"B1 빈 줄 {a}→{b}", sum(v) / len(v) >= 0.5, f"빈 줄 있음 {sum(v)}/{len(v)}", "WARN")
    items = [p for p in paras if p["cls"] in ("□", "○", "-") and zone(p) == "본문"]
    if items:
        spaced = sum((p["prev"] or 0) > 5 or (p["next"] or 0) > 5 for p in items)
        add("B2 문단 위·아래 간격 0(빈 문단으로 띄움)", spaced / len(items) <= MAX_OFF, f"간격 5pt 넘음 {spaced}/{len(items)}", "WARN")

    # 3-1. 기호 앞뒤 공백(layout.json marks): 들여쓰기는 공백으로 한다
    lead_ok = {"□": {""}, "○": {" "}, "-": {"  ", "   "}, "*": {"    ", "     "}}
    for cls, ok in lead_ok.items():
        xs = [p for p in paras if p["cls"] == cls and zone(p) == "본문"]
        if len(xs) >= 3:
            off = [p for p in xs if p.get("lead") not in ok]
            add(f"M1 {cls} 기호 앞 공백 {sorted(len(s) for s in ok)}칸", len(off) / len(xs) <= MAX_OFF,
                f"벗어남 {len(off)}/{len(xs)}" + (f" 예: {off[0]['text'][:12]!r}" if off else ""), "WARN")
    marked = [p for p in paras if p["cls"] in ("□", "○", "-", "*") and zone(p) == "본문"]
    if marked:
        off = [p for p in marked if p.get("after") != " "]
        add("M2 기호 뒤 공백 1칸", len(off) / len(marked) <= MAX_OFF, f"벗어남 {len(off)}/{len(marked)}", "WARN")

    # 3-2. 빈 줄 크기: □ 앞은 크게(약 10pt), 근거(*) 앞은 작게(3~4pt)
    seq = [p for p in paras if zone(p) == "본문"]
    before_box, before_star = [], []
    for i, p in enumerate(seq):
        if p["cls"] != "빈줄":
            continue
        nxt = next((q["cls"] for q in seq[i + 1:] if q["cls"] != "빈줄"), None)
        (before_box if nxt == "□" else before_star if nxt == "*" else []).append(p.get("size") or 0)
    if len(before_box) >= 2:
        add("B3 □ 앞 빈 줄 8pt 이상", sum(s >= 8 for s in before_box) / len(before_box) >= 0.5,
            f"8pt 이상 {sum(s >= 8 for s in before_box)}/{len(before_box)}", "WARN")
    if len(before_star) >= 2:
        add("B4 * 앞 빈 줄 6pt 이하", sum(s <= 6 for s in before_star) / len(before_star) >= 0.5,
            f"6pt 이하 {sum(s <= 6 for s in before_star)}/{len(before_star)}", "WARN")

    # 3-3. 장 띠·자료 표 테두리(layout.json boxes)
    tables = [t for t in doc.get("_tables", []) if t["depth"] == 1]
    bars = [t for t in tables if "장" in t["cls_set"] and t["rows"] * t["cols"] <= 3]
    if bars:
        ok = [t for t in bars if any(k.startswith("top:") and "없음" not in k for k in t["borders"])
              and any(k.startswith("bottom:") and "없음" not in k for k in t["borders"])]
        add("D1 장 띠 위·아래 선", len(ok) / len(bars) >= 0.75, f"위아래 선 있음 {len(ok)}/{len(bars)}", "WARN")
    data = [t for t in tables if t["rows"] >= 2 and t["cols"] >= 2]
    if data:
        thin = [t for t in data if any(k.startswith("left:SOLID 0.1") for k in t["borders"])]
        add("D2 자료 표 실선 0.1~0.12mm", len(thin) / len(data) >= 0.5, f"{len(thin)}/{len(data)}", "WARN")

    # 3-4. 그림·도형·글상자·다이어그램·표 배치(layout.json objects)
    shapes = [s for s in doc.get("_shapes", []) if s["group"] == 0 and not s["in_shape"]]
    objs = [s for s in shapes if s["kind"] in ("pic", "container")] + data
    if objs:
        inline = sum(bool(o.get("inline")) for o in objs)
        add("O1 그림·다이어그램·표는 글자처럼 취급", inline / len(objs) >= 0.75, f"{inline}/{len(objs)}", "WARN")
    floating = [s for s in shapes if s["kind"] == "rect" and s["has_text"] and not s["inline"]]
    add("O2 떠 있는 글상자 없음(상자는 1칸 표로)", not floating, f"{len(floating)}개", "WARN")
    if data:
        full = sum((t["width_mm"] or 0) >= 0.9 * 170 for t in data)
        add("O3 자료 표 본문 폭", full / len(data) >= 0.75, f"{full}/{len(data)}", "WARN")
        rep = sum(bool(t.get("repeat_header")) for t in data)
        add("O4 자료 표 머리 행 반복", rep / len(data) >= 0.75, f"{rep}/{len(data)}", "WARN")

    # 4. 줄 수
    circ = [p for p in paras if p["cls"] == "○" and zone(p) == "본문"]
    if circ:
        # 한/글 저장본은 조판 줄 수(linesegarray), 생성본은 조판 정보가 없어 글자 수로 추정(15pt 한 줄 약 40자, 실측)
        est = any(not p.get("lines") for p in circ)
        n_lines = [p["lines"] if p.get("lines") else -(-len(p["text"].strip()) // 40) for p in circ]
        long3 = sum(n > 2 for n in n_lines)
        add("L1 ㅇ 2줄 이내", long3 / len(circ) <= 0.10, f"3줄 이상 {long3}/{len(circ)}" + (" (글자 수로 추정)" if est else ""), "WARN")

    # 5. 문체
    texts = [p["text"].strip() for p in paras if p["cls"] in ("□", "○", "-", "*", "※") and zone(p) != "표" and len(p["text"].strip()) > 6]
    if texts:
        period = [t for t in texts if t.endswith(".")]
        verb = [t for t in texts if re.search(r"(다|습니다|니다)[.]?$", t)]
        hamim = [t for t in texts if re.search(r"(함|됨|임|있음|없음)[.]?$", t) and not t.endswith("포함")]
        add("W1 마침표 없음", len(period) / len(texts) <= 0.05, f"{len(period)}/{len(texts)}" + (f" 예: {period[0][-15:]!r}" if period else ""))
        add("W2 서술형(~다) 없음", len(verb) / len(texts) <= 0.02, f"{len(verb)}/{len(texts)}" + (f" 예: {verb[0][-15:]!r}" if verb else ""))
        add("W3 ~함·~임 끝맺음 적게", len(hamim) / len(texts) <= 0.10, f"{len(hamim)}/{len(texts)}", "WARN")
        whole = "\n".join(texts)
        bad = [(x["long"], x["short"], whole.count(x["long"])) for x in LEX["long_vs_short"]
               if x["verdict"] == "긴 꼴 피함" and x["long"] not in ("입니다",) and whole.count(x["long"])]
        add("W4 긴 꼴 피함", not bad, ", ".join(f"{a}→{b} {n}회" for a, b, n in bad) or "없음", "WARN")
    return res


KEY = {"글꼴": "font", "크기": "size", "장평": "ratio", "자간": "spacing", "줄간격": "ls", "내어쓰기": "indent", "굵게 안 함": "bold"}


def batch():
    from common import ROOT, is_detail, kept
    rows = [r for r in kept() if r["형식"] == "hwpx" and is_detail(r)]
    scores = []
    from collections import Counter
    rule_fail = Counter()
    for r in rows:
        res = check(ROOT / r["경로"])
        rule_fail.update(x["rule"] for x in res if x["result"] == "FAIL")
        fails = sum(x["result"] == "FAIL" for x in res)
        passed = sum(x["result"] == "PASS" for x in res)
        scores.append((passed / len(res), fails, r["경로"]))
    scores.sort(reverse=True)
    EV.mkdir(parents=True, exist_ok=True)
    out = EV / "check_batch.csv"
    out.write_text("통과율,FAIL수,경로\n" + "\n".join(f"{s:.3f},{f},{p}" for s, f, p in scores), encoding="utf-8-sig")
    no_fail = sum(f == 0 for _, f, _ in scores)
    print(f"실제 보고서 {len(scores)}건: FAIL 0건인 문서 {no_fail}건, 통과율 중앙값 {scores[len(scores) // 2][0]:.2f}")
    for s, f, p in scores[:5]:
        print(f"  {s:.2f} FAIL{f} {p}")
    print("FAIL 많은 규칙:", ", ".join(f"{k} {v}" for k, v in rule_fail.most_common(12)))


def main():
    sys.stdout.reconfigure(encoding="utf-8")  # Windows 콘솔(cp949)에서 ➊ 같은 글자가 깨지지 않게
    if sys.argv[1:] == ["--batch"]:
        return batch()
    res = check(Path(sys.argv[1]))
    if "--json" in sys.argv:
        print(json.dumps(res, ensure_ascii=False, indent=1))
    else:
        for x in res:
            print(f"[{x['result']:4}] {x['rule']}: {x['detail']}")
        print(f"\nPASS {sum(x['result'] == 'PASS' for x in res)} / WARN {sum(x['result'] == 'WARN' for x in res)} / FAIL {sum(x['result'] == 'FAIL' for x in res)}")
    sys.exit(1 if any(x["result"] == "FAIL" for x in res) else 0)


if __name__ == "__main__":
    main()
