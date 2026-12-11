"""PDF 보고서를 생성 프로그램으로 분류하고, 줄별 글꼴·크기·글과 쪽 여백 근사를 잰다.

사용: python -I measure_pdf.py <reference-reports 폴더> <evidence 폴더>
출력: pdf_producer.csv(분류·여백·쪽번호), pdf_lines.jsonl(줄별 글꼴·크기·위계·글)
- 한/글에서 저장한 PDF만 '수치근사'에 쓰고, 나머지는 문체·구성에만 쓴다.
"""
import csv
import json
import re
import statistics
import sys
from pathlib import Path

import fitz  # PyMuPDF

sys.path.insert(0, str(Path(__file__).parent))
from measure_hwpx import marker_class  # noqa: E402

PT_MM = 25.4 / 72
PAGENUM = re.compile(r"^[-–]\s*\d{1,3}\s*[-–]$|^\d{1,3}$|^-\s*[ivxlc]+\s*-$", re.I)


def classify(meta: dict, xmp: str) -> str:
    s = " ".join(str(v) for v in (meta.get("producer"), meta.get("creator"))) + " " + (xmp or "")
    if re.search(r"Hancom|Hwp|한컴|HWP", s):
        return "한글"
    if re.search(r"InDesign|Illustrator|PowerPoint|QuarkXPress|Publisher", s, re.I):
        return "디자인"
    if re.search(r"Print To PDF|Distiller|PScript|Ghostscript|Word", s, re.I):
        return "인쇄·기타"
    return "미상"


def clean_font(name: str) -> str:
    return re.sub(r"^[A-Z]{6}\+", "", name or "")


def measure(path: Path):
    doc = fitz.open(path)
    meta = doc.metadata or {}
    xmp = doc.get_xml_metadata() or ""
    lines, tops, bottoms, lefts, rights, pagenums = [], [], [], [], [], []
    for pno, page in enumerate(doc):
        W, H = page.rect.width, page.rect.height
        page_lines = []
        for b in page.get_text("dict")["blocks"]:
            for ln in b.get("lines", []):
                spans = [s for s in ln["spans"] if s["text"].strip()]
                if not spans:
                    continue
                text = "".join(s["text"] for s in ln["spans"]).strip()
                main = max(spans, key=lambda s: len(s["text"].strip()))
                x0, y0, x1, y1 = ln["bbox"]
                page_lines.append((text, main, x0, y0, x1, y1))
        body = []
        for text, main, x0, y0, x1, y1 in page_lines:
            if y0 > H * 0.88 and PAGENUM.match(text.replace(" ", "")):
                pagenums.append(text.replace(" ", ""))
                continue
            body.append((x0, y0, x1, y1))
            mk, cls = marker_class(text)
            lines.append({"page": pno, "text": text, "marker": mk, "cls": cls,
                          "font": clean_font(main["font"]), "size": round(main["size"], 1),
                          "bold": bool(main["flags"] & 16) or "Bold" in main["font"],
                          "x0_mm": round(x0 * PT_MM, 1)})
        if body:
            tops.append(min(b[1] for b in body) * PT_MM)
            bottoms.append((H - max(b[3] for b in body)) * PT_MM)
            lefts.append(min(b[0] for b in body) * PT_MM)
            rights.append((W - max(b[2] for b in body)) * PT_MM)
    page = doc[0].rect
    med = lambda xs: round(statistics.median(xs), 1) if xs else ""  # noqa: E731
    info = {
        "producer": meta.get("producer", ""), "creator": meta.get("creator", ""),
        "분류": classify(meta, xmp), "pages": len(doc),
        "width_mm": round(page.width * PT_MM), "height_mm": round(page.height * PT_MM),
        "text_top_mm": med(tops), "text_bottom_mm": med(bottoms),
        "text_left_mm": med(lefts), "text_right_mm": med(rights),
        "pagenum_sample": pagenums[1] if len(pagenums) > 1 else (pagenums[0] if pagenums else ""),
        "pagenum_pages": len(pagenums),
    }
    return info, lines


def main():
    root, ev = Path(sys.argv[1]), Path(sys.argv[2])
    rows = [r for r in csv.DictReader(open(root / "INDEX.csv", encoding="utf-8-sig")) if r["형식"] == "pdf"]
    out = []
    with open(ev / "pdf_lines.jsonl", "w", encoding="utf-8") as fp:
        for r in rows:
            info, lines = measure(root / r["경로"])
            out.append({"경로": r["경로"], "기관": r["기관"], "분석층위": r["분석층위"], "유형": r["유형"], **info})
            for i, ln in enumerate(lines):
                fp.write(json.dumps({"경로": r["경로"], "i": i, **ln}, ensure_ascii=False) + "\n")
    with open(ev / "pdf_producer.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(out[0]))
        w.writeheader()
        w.writerows(out)
    counts = {}
    for o in out:
        counts[o["분류"]] = counts.get(o["분류"], 0) + 1
    print(len(out), counts)


if __name__ == "__main__":
    main()
