"""제목 상자·장 띠·□ 띠·상자·표·기호 앞뒤 공백·빈 줄 크기를 기관 단위로 센다.

사용: python -I analyze_layout.py
입력: evidence/hwpx_paras.jsonl, hwpx_tables.jsonl (measure_hwpx 결과, 2026 세부기준만)
출력: ../layout.json, evidence/layout_report.md
"""
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from common import EV, STD, is_detail, kept, zone  # noqa: E402

OUT = STD
DATE = re.compile(r"^\s*20\d{2}\s*\.\s*\d{1,2}\s*\.\s*\d{1,2}\s*\.?\s*(\([월화수목금토일]\))?\s*$")


def load():
    rows = {r["경로"]: r["기관"] for r in kept() if r["형식"] == "hwpx" and is_detail(r)}
    paras, tables = defaultdict(list), defaultdict(list)
    for line in open(EV / "hwpx_paras.jsonl", encoding="utf-8"):
        p = json.loads(line)
        if p["경로"] in rows:
            paras[p["경로"]].append(p)
    for line in open(EV / "hwpx_tables.jsonl", encoding="utf-8"):
        t = json.loads(line)
        if t["경로"] in rows:
            tables[t["경로"]].append(t)
    return rows, paras, tables


def agency_vote(per_doc: dict, rows: dict) -> dict:
    """문서별 값 → 기관별 최빈 → 기관 수. 반환: {값: 기관 수, '_N': 분모}"""
    by_ag = defaultdict(Counter)
    for path, v in per_doc.items():
        if v is not None:
            by_ag[rows[path]][json.dumps(v, ensure_ascii=False)] += 1
    c = Counter(v.most_common(1)[0][0] for v in by_ag.values())
    return {"N": len(by_ag), "dist": [[json.loads(k), n] for k, n in c.most_common(6)]}


def style(p):
    return {k: p.get(k) for k in ("font", "size", "bold", "color", "align", "ratio", "spacing")}


def cover(paras):
    """표지: 앞 40문단 안에 날짜만 있는 줄이 있으면 표지로 본다."""
    head = paras[:40]
    di = next((i for i, p in enumerate(head) if DATE.match(p["text"])), None)
    if di is None:
        return None
    body = [p for p in head[:di] if p["cls"] not in ("빈줄", "개체") and p["text"].strip()]
    title = max(body, key=lambda p: p.get("size") or 0) if body else None
    after = [p for p in head[di + 1:] if p["text"].strip()]
    org = after[0] if after else None
    return {
        "title": style(title) | {"in_table": title["tbl_depth"] > 0} if title else None,
        "date": style(head[di]),
        "org": (style(org) | {"spaced": bool(re.search(r"(\S\s+){3,}", org["text"].strip()))}) if org else None,
    }


def classify_table(t):
    first, cs = t["first_cls"], set(t["cls_set"])
    if "장" in cs and t["rows"] * t["cols"] <= 3:
        return "장 띠"
    if first == "□" and t["rows"] * t["cols"] == 1:
        return "□ 띠"
    if first in ("◈", "◇") or "요약" in t["first_text"][:6]:
        return "요약 상자"
    if first in ("☞", "▶") or t["first_text"].startswith(("⇒", "⇨")):
        return "결론 상자"
    if (t.get("max_size") or 0) >= 18 and t["rows"] * t["cols"] <= 3:
        return "제목 상자"
    if t["rows"] >= 2 and t["cols"] >= 2:
        return "자료 표"
    return "기타 상자"


def border_sig(t):
    """상하좌우 테두리 요약: 가장 흔한 값만."""
    b = t["borders"]
    sig = {}
    for side in ("top", "bottom", "left", "right"):
        vals = {k.split(":", 1)[1]: n for k, n in b.items() if k.startswith(side + ":")}
        sig[side] = max(vals, key=vals.get) if vals else "?"
    return sig


def main():
    rows, paras, tables = load()
    rep = ["# 편집 세부 실측 보고 (2026 세부기준 HWPX, 기관 단위)\n"]
    result = {"schema_version": "2.0", "_generated": "scripts/analyze_layout.py",
              "_source": f"2026 세부기준 HWPX {len(paras)}건·{len(set(rows.values()))}개 기관"}

    # 1. 표지
    cov = {p: cover(v) for p, v in paras.items()}
    has = {p: c is not None for p, c in cov.items()}
    result["cover"] = {
        "present": agency_vote(has, rows),
        "title": agency_vote({p: (c["title"] if c else None) for p, c in cov.items()}, rows),
        "title_size": agency_vote({p: c["title"]["size"] if c and c["title"] else None for p, c in cov.items()}, rows),
        "title_font": agency_vote({p: c["title"]["font"] if c and c["title"] else None for p, c in cov.items()}, rows),
        "date": agency_vote({p: (c["date"]["font"], c["date"]["size"]) if c else None for p, c in cov.items()}, rows),
        "org": agency_vote({p: (c["org"]["font"], c["org"]["size"], c["org"]["spaced"]) if c and c["org"] else None
                            for p, c in cov.items()}, rows),
    }

    # 2. 상자·띠·표
    kinds = defaultdict(dict)
    for path, ts in tables.items():
        for t in ts:
            if t["depth"] != 1:
                continue
            k = classify_table(t)
            kinds[k].setdefault(path, []).append(t)
    boxes = {}
    for k, per in kinds.items():
        def pick(f):
            return {p: Counter(json.dumps(f(t), ensure_ascii=False) for t in ts).most_common(1)[0][0] for p, ts in per.items()}
        boxes[k] = {
            "docs": len(per), "agencies": len({rows[p] for p in per}),
            "shape": agency_vote({p: json.loads(v) for p, v in pick(lambda t: [t["rows"], t["cols"]]).items()}, rows),
            "fill": agency_vote({p: json.loads(v) for p, v in pick(lambda t: sorted(t["fills"])).items()}, rows),
            "border": agency_vote({p: json.loads(v) for p, v in pick(border_sig).items()}, rows),
            "text": agency_vote({p: json.loads(v) for p, v in pick(
                lambda t: [t.get("max_font"), t.get("max_size"), t.get("max_bold"), t.get("max_color"), t.get("max_align")]).items()}, rows),
            "width_mm": agency_vote({p: json.loads(v) for p, v in pick(lambda t: t["width_mm"]).items()}, rows),
        }
    boxes["_N"] = len(set(rows.values()))
    result["boxes"] = boxes

    # 3. 장 제목: 표 안/본문 줄, 앞에 쪽 나눔
    ch = {}
    for path, ps in paras.items():
        cs = [p for p in ps if p["cls"] == "장"]
        if cs:
            ch[path] = {"in_table": sum(p["tbl_depth"] > 0 for p in cs) * 2 > len(cs)}
    result["chapter"] = {"in_table": agency_vote({p: v["in_table"] for p, v in ch.items()}, rows)}

    # 4. 기호 앞뒤 공백(본문)
    marks = {}
    for cls in ("□", "○", "-", "*", "※"):
        lead, after = {}, {}
        for path, ps in paras.items():
            xs = [p for p in ps if p["cls"] == cls and zone(p) == "본문"]
            if len(xs) >= 3:
                lead[path] = Counter(p["lead"].replace("　", "□전각").replace("\t", "→탭") for p in xs).most_common(1)[0][0]
                after[path] = Counter(p["after"].replace("　", "□전각").replace("\t", "→탭") for p in xs).most_common(1)[0][0]
        marks[cls] = {"lead": agency_vote(lead, rows), "after": agency_vote(after, rows)}
    result["marks"] = marks

    # 5. 빈 줄 크기: 앞뒤 위계별
    bsize = defaultdict(dict)
    for path, ps in paras.items():
        body = [p for p in ps if zone(p) == "본문"]
        per = defaultdict(list)
        for i, p in enumerate(body):
            if p["cls"] != "빈줄":
                continue
            prev = next((q["cls"] for q in reversed(body[:i]) if q["cls"] != "빈줄"), None)
            nxt = next((q["cls"] for q in body[i + 1:] if q["cls"] != "빈줄"), None)
            per[f"{prev}→{nxt}"].append(p.get("size"))
        for k, v in per.items():
            bsize[k][path] = Counter(v).most_common(1)[0][0]
    result["blank_size_by_transition"] = {k: agency_vote(v, rows) for k, v in bsize.items()
                                          if k in ("□→○", "○→○", "○→*", "*→○", "○→□", "장→□", "개체→□", "□→□", "*→□", "○→-", "-→○")}

    (OUT / "layout.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    rep.append("```json\n" + json.dumps(result, ensure_ascii=False, indent=1) + "\n```\n")
    (EV / "layout_report.md").write_text("\n".join(rep), encoding="utf-8")
    print("ok", {k: v["docs"] for k, v in boxes.items() if k != "_N"})


if __name__ == "__main__":
    main()
