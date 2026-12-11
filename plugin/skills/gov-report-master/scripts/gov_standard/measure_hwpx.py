"""HWPX 보고서의 쪽 설정과 문단별 서식을 잰다.

사용: python -I measure_hwpx.py <reference-reports 폴더> <evidence 폴더>
- INDEX.csv 의 hwpx 만 읽는다.
- 표·글상자 안 문단까지 모두 훑고, 문단마다 실제 적용된 paraPr·charPr 을 풀어 적는다.
출력: hwpx_docs.csv(문서별 쪽 설정), hwpx_paras.jsonl(문단별 서식+글)
"""
import csv
import json
import re
import sys
import zipfile
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

NS = {
    "hh": "http://www.hancom.co.kr/hwpml/2011/head",
    "hp": "http://www.hancom.co.kr/hwpml/2011/paragraph",
    "hs": "http://www.hancom.co.kr/hwpml/2011/section",
    "hc": "http://www.hancom.co.kr/hwpml/2011/core",
}
HP = "{%s}" % NS["hp"]
OBJECTS = ("tbl", "pic", "rect", "drawText", "container", "ole", "equation", "secPr", "line", "ellipse", "polygon", "curve", "arc")
SHAPES = ("pic", "rect", "ellipse", "line", "polygon", "arc", "curve", "connectLine", "container", "ole", "chart", "textart", "equation")


def shape_entry(el, local: str, at: int) -> dict:
    """그림·도형·묶음 개체 하나의 배치·크기·선·채움."""
    sz, pos = el.find(HP + "sz"), el.find(HP + "pos")
    e = {"kind": local, "at": at, "group": int(el.get("groupLevel", 0)), "wrap": el.get("textWrap"),
         "w_mm": round(int(sz.get("width")) / MM, 1) if sz is not None else None,
         "h_mm": round(int(sz.get("height")) / MM, 1) if sz is not None else None,
         "inline": pos is not None and pos.get("treatAsChar") == "1",
         "halign": pos.get("horzAlign") if pos is not None else None,
         "has_text": el.find(HP + "drawText") is not None}
    ln = el.find(HP + "lineShape")
    if ln is not None:
        e["line"] = f"{ln.get('style')} {round(int(ln.get('width', 0)) / MM, 2)}mm {ln.get('color')}"
    wb = el.find(".//{%s}winBrush" % NS["hc"])
    if wb is not None and local != "container":
        e["fill"] = wb.get("faceColor")
    if local == "rect":
        e["round"] = int(el.get("ratio", 0))
    sh = el.find(HP + "shadow")
    if sh is not None:
        e["shadow"] = sh.get("type")
    if local == "pic":
        cm = el.find(HP + "shapeComment")
        m = re.search(r"이름:\s*\S+\.(\w+)", cm.text or "") if cm is not None else None
        e["src_ext"] = m.group(1).lower() if m else ""
    if local == "container":
        e["children"] = dict(Counter(c.tag.split("}")[1] for c in el if c.tag.split("}")[1] in SHAPES))
    return e
MM = 283.465  # HWPUNIT per mm


def q(tag: str) -> str:
    p, t = tag.split(":")
    return "{%s}%s" % (NS[p], t)


def marker_class(text: str) -> tuple[str, str]:
    """문단 첫 글자로 위계를 판정한다."""
    s = text.lstrip(" 　\t")
    if not s:
        return "", "빈줄"
    c = s[0]
    if re.match(r"^[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ]", s):
        return c, "장"
    if re.match(r"^\d{1,2}\s*[.)]\s", s):
        return s[:2].strip(), "번호"
    table = {
        "□": "□", "■": "□", "○": "○", "ㅇ": "○", "ᄋ": "○", "◦": "○", "∘": "○", "❍": "○", "●": "●", "▪": "▪",
        "-": "-", "－": "-", "‐": "-", "–": "-", "―": "-", "·": "·", "•": "·", "‧": "·",
        "※": "※", "*": "*", "＊": "*", "◈": "◈", "◆": "◆", "◇": "◇", "❖": "◈",
        "▶": "▶", "►": "▶", "▸": "▶", "☞": "☞", "<": "<", "〈": "<", "【": "【", "[": "[",
    }
    if c in table:
        return c, table[c]
    if c in "①②③④⑤⑥⑦⑧⑨⑩➊➋➌➍➎❶❷❸❹❺":
        return c, "원문자"
    if c in "(（":
        return c, "괄호"
    return c, "기타"


class Header:
    def __init__(self, xml: bytes):
        root = ET.fromstring(xml)
        self.fonts = {}
        for ff in root.iter(q("hh:fontface")):
            if ff.get("lang") == "HANGUL":
                self.fonts = {f.get("id"): f.get("face") for f in ff.iter(q("hh:font"))}
        self.chars = {c.get("id"): self._char(c) for c in root.iter(q("hh:charPr"))}
        self.paras = {p.get("id"): self._para(p) for p in root.iter(q("hh:paraPr"))}
        self.fills = {b.get("id"): self._fill(b) for b in root.iter(q("hh:borderFill"))}
        self.tables = []  # walk 가 채운다
        self.shapes = []

    @staticmethod
    def _fill(b):
        def side(tag):
            e = b.find(q("hh:" + tag))
            if e is None or e.get("type") in (None, "NONE"):
                return "없음"
            return f"{e.get('type')} {e.get('width')} {e.get('color')}"

        wb = b.find(".//" + q("hc:winBrush"))
        face = wb.get("faceColor") if wb is not None else None
        return {"fill": face if face and face.lower() not in ("none", "#ffffff") else "없음",
                "top": side("topBorder"), "bottom": side("bottomBorder"),
                "left": side("leftBorder"), "right": side("rightBorder")}

    def _char(self, c):
        ref = c.find(q("hh:fontRef"))
        rel = c.find(q("hh:relSz"))
        ratio = c.find(q("hh:ratio"))
        sp = c.find(q("hh:spacing"))
        ul = c.find(q("hh:underline"))
        size = int(c.get("height")) * int(rel.get("hangul", 100) if rel is not None else 100) / 10000
        return {
            "font": self.fonts.get(ref.get("hangul")) if ref is not None else None,
            "size": round(size, 1),
            "ratio": int(ratio.get("hangul")) if ratio is not None else 100,
            "spacing": int(sp.get("hangul")) if sp is not None else 0,
            "bold": c.find(q("hh:bold")) is not None,
            "italic": c.find(q("hh:italic")) is not None,
            "underline": ul is not None and ul.get("type") != "NONE",
            "color": c.get("textColor"),
        }

    def _para(self, p):
        node, div = p, 100
        sw = p.find(q("hp:switch"))
        if sw is not None and sw.find(q("hp:default")) is not None:
            node, div = sw.find(q("hp:default")), 200
        m = node.find(q("hh:margin"))
        ls = node.find(q("hh:lineSpacing"))
        al = p.find(q("hh:align"))

        def val(tag):
            e = m.find(q("hc:" + tag)) if m is not None else None
            # 한/글 저장본(hp:switch)의 default 는 화면 pt×200(겸직 기준서 □ 26pt = -5200 확인).
            # switch 없는 한 벌(kordoc 생성본)은 한/글이 pt×100 으로 읽는다(재저장으로 확인).
            return round(int(e.get("value")) / div, 1) if e is not None else 0.0

        return {
            "align": al.get("horizontal") if al is not None else None,
            "ls_type": ls.get("type") if ls is not None else None,
            "ls": int(ls.get("value")) if ls is not None else None,
            "indent": val("intent"), "left": val("left"), "right": val("right"),
            "prev": val("prev"), "next": val("next"),
        }


def run_text(run) -> str:
    out = []
    for t in run.findall(HP + "t"):
        out.append(t.text or "")
        for x in t:
            out.append(("\t" if x.tag == HP + "tab" else "") + (x.tail or ""))
    return "".join(out)


def spacing_marks(text: str, cls: str) -> tuple[str, str]:
    """기호 앞 공백과 기호 뒤 공백을 그대로 돌려준다(전각 공백은 '　', 탭은 '\\t')."""
    lead = text[: len(text) - len(text.lstrip(" 　\t"))]
    rest = text[len(lead):]
    if cls in ("빈줄", "개체", "기타", "괄호") or not rest:
        return lead, ""
    after = rest[1:][: len(rest[1:]) - len(rest[1:].lstrip(" 　\t"))]
    return lead, after


def walk(node, ctx, out, hdr):
    """node 아래 문단을 순서대로 모은다. ctx: 표 깊이·표 크기·상자 여부."""
    for child in node:
        tag = child.tag
        if tag == HP + "p":
            runs = child.findall(HP + "run")
            pieces = [(run_text(r), r.get("charPrIDRef")) for r in runs]
            text = "".join(t for t, _ in pieces)
            weight = Counter()
            bold_chars = 0
            for t, cid in pieces:
                n = len(re.sub(r"\s", "", t))
                weight[cid] += n
                if n and hdr.chars.get(cid, {}).get("bold"):
                    bold_chars += n
            if not text.strip():  # 빈 문단은 첫 run 서식(빈 줄 크기)
                cid = runs[0].get("charPrIDRef") if runs else None
            else:
                cid = weight.most_common(1)[0][0]
            mk, cls = marker_class(text)
            if cls == "빈줄" and any(r.find(".//" + HP + t) is not None for r in runs for t in OBJECTS):
                cls = "개체"  # 표·상자·그림·구역 정의를 품은 문단은 빈 줄이 아니다
            lines = child.find(HP + "linesegarray")
            lead, after = spacing_marks(text, cls)
            out.append({
                "text": text, "marker": mk, "cls": cls, **ctx,
                "lead": lead, "after": after, "page_break": child.get("pageBreak") == "1",
                "lines": len(lines) if lines is not None else None,
                "bold_ratio": round(bold_chars / max(1, len(re.sub(r"\s", "", text))), 2),
                **hdr.chars.get(cid, {}), **hdr.paras.get(child.get("paraPrIDRef"), {}),
            })
            for r in runs:
                walk(r, ctx, out, hdr)
        elif tag == HP + "tbl":
            tid = len(hdr.tables)
            sub = {**ctx, "tbl_depth": ctx["tbl_depth"] + 1, "tbl_id": tid,
                   "tbl_rows": int(child.get("rowCnt", 0)), "tbl_cols": int(child.get("colCnt", 0))}
            sz = child.find(HP + "sz")
            pos = child.find(HP + "pos")
            entry = {"t": tid, "depth": sub["tbl_depth"], "rows": sub["tbl_rows"], "cols": sub["tbl_cols"],
                     "width_mm": round(int(sz.get("width")) / MM) if sz is not None else None,
                     "at": len(out) - 1, "in_shape": ctx["in_shape"],
                     "inline": pos is not None and pos.get("treatAsChar") == "1",
                     "repeat_header": child.get("repeatHeader") == "1"}
            hdr.tables.append(entry)
            start = len(out)
            cells = [tc for tr in child.findall(HP + "tr") for tc in tr.findall(HP + "tc")]
            fills = Counter(hdr.fills.get(tc.get("borderFillIDRef"), {}).get("fill", "?") for tc in cells)
            borders = Counter()
            for tc in cells:
                f = hdr.fills.get(tc.get("borderFillIDRef"), {})
                borders.update(f"{k}:{f.get(k)}" for k in ("top", "bottom", "left", "right"))
            entry["fills"] = dict(fills.most_common(4))
            entry["borders"] = dict(borders.most_common(8))
            walk(child, sub, out, hdr)
            inner = [p for p in out[start:] if p["cls"] not in ("빈줄", "개체")]
            entry["first_text"] = inner[0]["text"].strip()[:40] if inner else ""
            entry["first_cls"] = inner[0]["cls"] if inner else ""
            entry["cls_set"] = sorted({p["cls"] for p in inner})
            big = max(inner, key=lambda p: p.get("size") or 0) if inner else {}
            entry.update({"max_size": big.get("size"), "max_font": big.get("font"), "max_color": big.get("color"),
                          "max_bold": big.get("bold"), "max_align": big.get("align")})
        elif tag.startswith(HP) and tag[len(HP):] in SHAPES:
            local = tag[len(HP):]
            e = shape_entry(child, local, len(out) - 1)  # at = 개체를 품은 문단 번호
            e["tbl_depth"], e["in_shape"] = ctx["tbl_depth"], ctx["in_shape"]
            hdr.shapes.append(e)
            walk(child, {**ctx, "in_shape": local}, out, hdr)  # 도형 안 글은 본문이 아니다
        elif tag == HP + "tc":
            bf = hdr.fills.get(child.get("borderFillIDRef"), {})
            walk(child, {**ctx, "cell_fill": bf.get("fill"), "cell_bottom": bf.get("bottom"), "cell_top": bf.get("top")}, out, hdr)
        elif tag in (HP + "header", HP + "footer"):
            continue  # 머리말·꼬리말은 문서 표에서 따로 잰다
        else:
            walk(child, ctx, out, hdr)


def page_info(sec_xml: bytes) -> dict:
    root = ET.fromstring(sec_xml)
    pp = root.find(".//" + q("hp:pagePr"))
    mg = pp.find(q("hp:margin"))
    info = {"landscape": pp.get("landscape"), "width_mm": round(int(pp.get("width")) / MM),
            "height_mm": round(int(pp.get("height")) / MM)}
    for k in ("top", "bottom", "left", "right", "header", "footer", "gutter"):
        info[k + "_mm"] = round(int(mg.get(k)) / MM, 1)
    pn = root.find(".//" + q("hp:pageNum"))
    info["pagenum_pos"] = pn.get("pos") if pn is not None else ""
    info["pagenum_fmt"] = pn.get("formatType") if pn is not None else ""
    info["pagenum_side"] = pn.get("sideChar") if pn is not None else ""
    for kind in ("header", "footer"):
        texts = []
        for e in root.iter(q("hp:" + kind)):
            texts.append("".join(run_text(r) for r in e.iter(HP + "run")).strip())
        info[kind + "_count"] = len(texts)
        info[kind + "_text"] = " / ".join(t for t in texts if t)[:80]
    return info


def measure(path: Path) -> tuple[dict, list]:
    z = zipfile.ZipFile(path)
    hdr = Header(z.read("Contents/header.xml"))
    secs = sorted(n for n in z.namelist() if re.match(r"Contents/section\d+\.xml$", n))
    paras = []
    doc = {"sections": len(secs)}
    for i, name in enumerate(secs):
        xml = z.read(name)
        if i == 0:
            doc.update(page_info(xml))
        walk(ET.fromstring(xml), {"section": i, "tbl_depth": 0, "tbl_rows": 0, "tbl_cols": 0, "tbl_id": None,
                                  "cell_fill": None, "cell_bottom": None, "cell_top": None, "in_shape": None}, paras, hdr)
    doc["paragraphs"] = len(paras)
    doc["_tables"] = hdr.tables  # main 이 따로 저장한다
    doc["_shapes"] = hdr.shapes
    return doc, paras


def main():
    root, ev = Path(sys.argv[1]), Path(sys.argv[2])
    ev.mkdir(parents=True, exist_ok=True)
    rows = [r for r in csv.DictReader(open(root / "INDEX.csv", encoding="utf-8-sig")) if r["형식"] == "hwpx"]
    docs, failed = [], []
    with open(ev / "hwpx_paras.jsonl", "w", encoding="utf-8") as fp, \
            open(ev / "hwpx_tables.jsonl", "w", encoding="utf-8") as ft, \
            open(ev / "hwpx_shapes.jsonl", "w", encoding="utf-8") as fs:
        for r in rows:
            try:
                doc, paras = measure(root / r["경로"])
            except Exception as e:  # 한 건 실패가 전체를 멈추지 않게, 실패는 기록
                failed.append((r["경로"], repr(e)))
                continue
            for t in doc.pop("_tables"):
                ft.write(json.dumps({"경로": r["경로"], **t}, ensure_ascii=False) + "\n")
            for s in doc.pop("_shapes"):
                fs.write(json.dumps({"경로": r["경로"], **s}, ensure_ascii=False) + "\n")
            docs.append({"경로": r["경로"], "기관": r["기관"], "분석층위": r["분석층위"], "유형": r["유형"], **doc})
            for i, p in enumerate(paras):
                fp.write(json.dumps({"경로": r["경로"], "i": i, **p}, ensure_ascii=False) + "\n")
    keys = list(dict.fromkeys(k for d in docs for k in d))
    with open(ev / "hwpx_docs.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        w.writerows(docs)
    with open(ev / "hwpx_failed.txt", "w", encoding="utf-8") as f:
        f.write("\n".join(f"{a}\t{b}" for a, b in failed))
    print(f"measured={len(docs)} failed={len(failed)}")


if __name__ == "__main__":
    main()
