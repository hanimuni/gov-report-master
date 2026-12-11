"""그림·도형·글상자·다이어그램과 표 주변 요소(표 제목·단위·출처 줄)를 기관 단위로 센다.

사용: python -I analyze_objects.py
입력: evidence/hwpx_shapes.jsonl·hwpx_tables.jsonl·hwpx_paras.jsonl (2026 세부기준)
출력: ../layout.json 의 "objects" 항목을 갱신, evidence/objects_docs.csv(문서별)
"""
import csv
import json
import re
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from common import EV, STD, is_detail, kept, zone  # noqa: E402

TEXT_W = 170.0  # 좌우 여백 20mm 일 때 본문 폭
CAPTION = re.compile(r"^\s*[<〈]\s*\S.{0,90}[>〉]\s*$")  # < 제목 > (길이 제한 넉넉히)
UNIT = re.compile(r"\(\s*단위\s*[:：]")
SOURCE = re.compile(r"^\s*[*※]?\s*(자료|출처)\s*[:：]")


def load(name, rows):
    d = defaultdict(list)
    for line in open(EV / name, encoding="utf-8"):
        x = json.loads(line)
        if x["경로"] in rows:
            d[x["경로"]].append(x)
    return d


def vote(per_doc, rows):
    by_ag = defaultdict(Counter)
    for p, v in per_doc.items():
        if v is not None:
            by_ag[rows[p]][json.dumps(v, ensure_ascii=False)] += 1
    c = Counter(v.most_common(1)[0][0] for v in by_ag.values())
    return {"N": len(by_ag), "dist": [[json.loads(k), n] for k, n in c.most_common(6)]}


def around(paras, at):
    """개체를 품은 문단(at) 앞의 본문 줄 2개, 개체가 끝난 뒤 본문 줄 2개."""
    before = [p for p in reversed(paras[:max(at, 0)]) if zone(p) == "본문" and p["text"].strip()][:3]
    after = [p for p in paras[at + 1:] if zone(p) == "본문" and p["text"].strip()][:2]
    return before, after


def width_bin(w):
    if w is None:
        return None
    r = w / TEXT_W
    return "본문 폭(90%↑)" if r >= 0.9 else "2/3(60~90%)" if r >= 0.6 else "절반(30~60%)" if r >= 0.3 else "작게(30%↓)"


def main():
    rows = {r["경로"]: r["기관"] for r in kept() if r["형식"] == "hwpx" and is_detail(r)}
    shapes, tables, paras = load("hwpx_shapes.jsonl", rows), load("hwpx_tables.jsonl", rows), load("hwpx_paras.jsonl", rows)
    docs_out, res = [], {}

    # 1. 개체 사용(맨 위 개체만: 묶음 안·도형 안·표 안 제외)
    use = defaultdict(dict)
    per_kind = defaultdict(lambda: defaultdict(list))
    for path in rows:
        top = [s for s in shapes.get(path, []) if s["group"] == 0 and not s["in_shape"]]
        c = Counter("글상자" if s["kind"] == "rect" and s["has_text"] else s["kind"] for s in top)
        docs_out.append({"경로": path, "기관": rows[path], **{k: c.get(k, 0) for k in ("pic", "글상자", "rect", "container", "line", "ellipse", "ole", "chart")}})
        for k in ("pic", "글상자", "container"):
            use[k][path] = c.get(k, 0) > 0
        for s in top:
            k = "글상자" if s["kind"] == "rect" and s["has_text"] else s["kind"]
            per_kind[k][path].append(s)
    res["usage_agencies"] = {k: vote(v, rows) for k, v in use.items()}

    # 2. 배치·크기·모양
    for k in ("pic", "글상자", "container", "rect"):
        items = per_kind[k]
        if not items:
            continue
        def m(f):
            return {p: Counter(json.dumps(f(s), ensure_ascii=False) for s in ss).most_common(1)[0][0] for p, ss in items.items()}
        entry = {
            "docs": len(items), "agencies": len({rows[p] for p in items}),
            "inline": vote({p: json.loads(v) for p, v in m(lambda s: s["inline"]).items()}, rows),
            "wrap": vote({p: json.loads(v) for p, v in m(lambda s: s["wrap"]).items()}, rows),
            "width": vote({p: json.loads(v) for p, v in m(lambda s: width_bin(s["w_mm"])).items()}, rows),
        }
        if k in ("글상자", "rect"):
            entry["line"] = vote({p: json.loads(v) for p, v in m(lambda s: s.get("line")).items()}, rows)
            entry["fill"] = vote({p: json.loads(v) for p, v in m(lambda s: s.get("fill")).items()}, rows)
            entry["round"] = vote({p: json.loads(v) for p, v in m(lambda s: "둥근 모서리" if s.get("round") else "직각").items()}, rows)
            entry["shadow"] = vote({p: json.loads(v) for p, v in m(lambda s: s.get("shadow")).items()}, rows)
        if k == "pic":
            entry["source"] = vote({p: json.loads(v) for p, v in m(
                lambda s: "도식 붙여넣기(wmf·emf)" if s.get("src_ext") in ("wmf", "emf") else "사진·캡처(png·jpg·bmp·gif)" if s.get("src_ext") else "미상").items()}, rows)
        if k == "container":
            kids = Counter()
            for ss in items.values():
                for s in ss:
                    kids.update(s.get("children", {}))
            entry["children_total"] = dict(kids.most_common())
        res[k] = entry

    # 2-1. 다이어그램(묶음) 안 사각형 모양
    parts = defaultdict(list)
    for path in rows:
        for s in shapes.get(path, []):
            if s["group"] >= 1 and s["kind"] == "rect":
                parts[path].append(s)
    if parts:
        def mp(f):
            return {p: Counter(json.dumps(f(s), ensure_ascii=False) for s in ss).most_common(1)[0][0] for p, ss in parts.items()}
        res["diagram_rect"] = {
            "docs": len(parts), "agencies": len({rows[p] for p in parts}),
            "line": vote({p: json.loads(v) for p, v in mp(lambda s: s.get("line")).items()}, rows),
            "fill": vote({p: json.loads(v) for p, v in mp(lambda s: s.get("fill")).items()}, rows),
            "round": vote({p: json.loads(v) for p, v in mp(lambda s: "둥근 모서리" if s.get("round") else "직각").items()}, rows),
            "has_text": vote({p: json.loads(v) for p, v in mp(lambda s: s["has_text"]).items()}, rows),
        }

    # 3. 도형 안 글 서식
    inner = defaultdict(list)
    for path, ps in paras.items():
        xs = [p for p in ps if p.get("in_shape") and p["text"].strip()]
        if len(xs) >= 3:
            inner[path] = Counter((p["font"], p["size"]) for p in xs).most_common(1)[0][0]
    res["shape_text"] = vote({p: list(v) for p, v in inner.items()}, rows)

    # 4. 표·그림 주변: 제목(위), 단위(위), 출처(아래)
    caps = {"자료 표": defaultdict(list), "그림·도식": defaultdict(list)}
    for path in rows:
        ps = paras.get(path, [])
        cells = defaultdict(list)
        for p in ps:
            if p.get("tbl_id") is not None and p["text"].strip():
                cells[p["tbl_id"]].append(bool(re.search(r"\d", p["text"])))
        for t in tables.get(path, []):
            num = cells.get(t["t"], [])
            # 자료 표 = 2행 2열 이상이고 칸 글의 30% 이상에 숫자가 있는 표(배치용 표 제외)
            if t["depth"] == 1 and not t["in_shape"] and t["rows"] >= 2 and t["cols"] >= 2 and num and sum(num) / len(num) >= 0.3:
                caps["자료 표"][path].append(t["at"])
        for s in shapes.get(path, []):
            if s["group"] == 0 and not s["in_shape"] and s["kind"] in ("pic", "container") and (s["w_mm"] or 0) >= 60:
                caps["그림·도식"][path].append(s["at"])
    first_text = {(t["경로"], t["at"]): t["first_text"] for ts in tables.values() for t in ts}
    for k, per in caps.items():
        shares = defaultdict(lambda: defaultdict(list))  # 항목 → 기관 → [0/1 ...] (표마다)
        for path, ats in per.items():
            ps = paras[path]
            for a in ats:
                b, af = around(ps, a)
                inside = first_text.get((path, a), "") if k == "자료 표" else ""
                flags = {
                    "제목 < > (표 위)": any(CAPTION.match(p["text"]) for p in b),
                    "제목 < > (표 첫 행 안)": bool(re.match(r"^\s*[<〈]", inside)),
                    "단위 줄 (위 또는 첫 행)": any(UNIT.search(p["text"]) for p in b) or bool(UNIT.search(inside)),
                    "출처·주석 줄 (아래 자료:/출처:/*)": any(SOURCE.match(p["text"]) or p["cls"] in ("*", "※") for p in af[:1]),
                    "제목 < > (아래)": any(CAPTION.match(p["text"]) for p in af),
                }
                for f, v in flags.items():
                    shares[f][rows[path]].append(int(v))
        out = {}
        for f, by_ag in shares.items():
            ag_share = sorted(sum(v) / len(v) for v in by_ag.values())
            total = sum(len(v) for v in by_ag.values())
            out[f] = {"기관_중앙값": round(statistics.median(ag_share), 2), "쓰는_기관(30%↑)": sum(s >= 0.3 for s in ag_share),
                      "N": len(ag_share), "붙은_수/전체": f"{sum(sum(v) for v in by_ag.values())}/{total}"}
        res[f"{k} 주변(표·그림마다 붙는 비율)"] = out
    # 단위 줄 정렬·글꼴, 출처 줄 글꼴
    unit_style, src_style = {}, {}
    for path, ps in paras.items():
        us = [p for p in ps if zone(p) == "본문" and UNIT.search(p["text"]) and len(p["text"].strip()) < 30]
        ss = [p for p in ps if zone(p) == "본문" and SOURCE.match(p["text"])]
        if us:
            unit_style[path] = Counter((p["align"], p["font"], p["size"]) for p in us).most_common(1)[0][0]
        if ss:
            src_style[path] = Counter((p["font"], p["size"], p["lead"]) for p in ss).most_common(1)[0][0]
    res["단위 줄 (정렬·글꼴·크기)"] = vote({p: list(v) for p, v in unit_style.items()}, rows)
    res["출처 줄 (글꼴·크기·앞 공백)"] = vote({p: list(v) for p, v in src_style.items()}, rows)

    # 5. 표 배치
    res["자료 표 배치"] = {
        "inline": vote({p: Counter(t["inline"] for t in ts if t["depth"] == 1 and t["rows"] >= 2 and t["cols"] >= 2).most_common(1)[0][0]
                        for p, ts in tables.items() if any(t["depth"] == 1 and t["rows"] >= 2 and t["cols"] >= 2 for t in ts)}, rows),
        "repeat_header": vote({p: Counter(t["repeat_header"] for t in ts if t["depth"] == 1 and t["rows"] >= 2).most_common(1)[0][0]
                               for p, ts in tables.items() if any(t["depth"] == 1 and t["rows"] >= 2 for t in ts)}, rows),
        "width": vote({p: Counter(width_bin(t["width_mm"]) for t in ts if t["depth"] == 1 and t["rows"] >= 2 and t["cols"] >= 2).most_common(1)[0][0]
                       for p, ts in tables.items() if any(t["depth"] == 1 and t["rows"] >= 2 and t["cols"] >= 2 for t in ts)}, rows),
    }
    counts = {k: statistics.median(d[k] for d in docs_out) for k in ("pic", "글상자", "container")}
    res["문서당 개수 중앙값"] = counts

    lay = json.loads((STD / "layout.json").read_text(encoding="utf-8"))
    lay["objects"] = {"_source": f"2026 세부기준 HWPX {len(rows)}건", **res}
    (STD / "layout.json").write_text(json.dumps(lay, ensure_ascii=False, indent=1), encoding="utf-8")
    with open(EV / "objects_docs.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(docs_out[0]))
        w.writeheader()
        w.writerows(docs_out)
    print("ok", counts)


if __name__ == "__main__":
    main()
