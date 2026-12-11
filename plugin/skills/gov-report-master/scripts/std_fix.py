#!/usr/bin/env python3
"""std_fix.py — kordoc 이 만든 HWPX 를 정부 보고서 표준(references/17-gov-standard.md)에 맞춘다.

사용:  python std_fix.py <입력.hwpx> [-o 출력.hwpx]      (출력을 안 주면 입력을 덮어쓴다)

고치는 것 (수치는 profiles/standard/*.json 에서 읽는다)
  - 쪽 여백: 위·아래·머리말·꼬리말 10mm, 좌우 20mm
  - 본문 위계(□ ㅇ - * ※): 글꼴·크기·장평 100%·줄간격·내어쓰기, 왼쪽 여백 0, 문단 위아래 간격 0
  - 기호: 2단계 ○·ᄋ·◦·❍ → ㅇ(U+3147), 기호 뒤 탭 → 공백 1칸, 기호 앞 공백(□ 0·ㅇ 1·- 3·* 5칸)
  - 빈 문단: 자리별 크기(□ 앞 10pt, ㅇ 사이 6pt, * 앞 3pt …), 장 제목 앞에는 넣지 않음
  - 장 제목: 위아래 파란 이중선 1칸 표(HY헤드라인M 16pt, 굵게 안 함)
  - 요약 상자: 점선 0.12mm 테두리 / 표: 글자처럼 취급, 본문 폭을 넘으면 줄임
안 고치는 것: 문장(문체), 표 안 글, 표지·목차, 그림·도형.

새 글자·문단 모양은 원래 것을 고치지 않고 복제해 목록 끝에 잇는다(한/글은 참조 번호를 순번으로 읽는다, T9).
문단 여백은 한/글 저장본과 같은 두 벌(case = pt×100, default = pt×200)로 쓴다.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
STD = HERE.parent / "profiles" / "standard"
MM = 283.465  # HWPUNIT / mm
UNIT_CASE = "http://www.hancom.co.kr/hwpml/2016/HwpUnitChar"
LANGS = ("HANGUL", "LATIN", "HANJA", "JAPANESE", "OTHER", "SYMBOL", "USER")

PAGE = json.loads((STD / "page.json").read_text(encoding="utf-8"))
TYPO = json.loads((STD / "typography.json").read_text(encoding="utf-8"))
LAYOUT = json.loads((STD / "layout.json").read_text(encoding="utf-8"))

BODY = ("□", "○", "-", "*", "※")
LEVEL = {lv["marker_class"]: lv for lv in TYPO["levels"] if lv["zone"] == "본문" and lv["marker_class"] in BODY}
CHAPTER = next(lv for lv in TYPO["levels"] if lv["id"] == "L1")
MARK_CLASS = {"□": "□", "○": "○", "ㅇ": "○", "ᄋ": "○", "◦": "○", "❍": "○", "-": "-", "*": "*", "※": "※"}
OUT_MARK = {"□": "□", "○": "ㅇ", "-": "-", "*": "*", "※": "※"}
LEAD = {c: LAYOUT["marks"][c]["lead"]["dist"][0][0] for c in BODY}  # 기관 최빈 공백
BODY_W = round((210 - PAGE["margin_mm"]["left_mm"]["principle"] - PAGE["margin_mm"]["right_mm"]["principle"]) * MM)
BAND_PT = 16      # 장 띠 안 장 제목 크기(17번 2-1절, 8/20)
BAND_LS = 160     # 본인 판단: 띠 안 줄간격은 L1 허용 범위(160~300) 맨 아래로 띠를 낮게
BLANK_LS = 150    # 본인 판단: 빈 문단 줄간격(크기만 실측됨)
OBJECTS = ("<hp:tbl", "<hp:pic", "<hp:rect", "<hp:container", "<hp:ellipse", "<hp:line", "<hp:polygon",
           "<hp:curve", "<hp:arc", "<hp:equation", "<hp:ole", "<hp:secPr")
RE_T = re.compile(r"<hp:t(?: [^>]*)?>")
RE_MARK = re.compile(r"[ \t　]*([□○ㅇᄋ◦❍\-*※])((?:[ \t　]|<hp:tab\b[^>]*/>|<hp:nbSpace/>)*)")


def blank_pt(prev: str | None, cur: str) -> int | None:
    """빈 문단 크기(17번 3절). ※ 는 * 와 같이 본다(본인 판단: 실측 표에 ※ 칸이 따로 없음)."""
    note = ("*", "※")
    if prev is None or cur not in BODY:
        return None
    if prev == "장" or cur == "□":
        return 10
    if cur in note:
        return None if prev in note else 3
    if prev in note:
        return 8
    return 6  # □→ㅇ, ㅇ→ㅇ, ㅇ→-, 표→ㅇ. -→- 는 본인 판단(ㅇ→ㅇ 과 같게)


# ── 문단 나누기·글 읽기 ─────────────────────────────────────────────────────

def top_paras(sec: str) -> list[tuple[int, int]]:
    """구역 바로 아래 문단(표 안 문단 제외)의 위치."""
    spans, depth, start = [], 0, 0
    for m in re.finditer(r"<hp:p\b[^>]*?(/?)>|</hp:p>", sec):
        if m.group(0) == "</hp:p>":
            depth -= 1
            if depth == 0:
                spans.append((start, m.end()))
        elif m.group(1) == "/":
            if depth == 0:
                spans.append((m.start(), m.end()))
        else:
            if depth == 0:
                start = m.start()
            depth += 1
    return spans


def strip_sublists(px: str) -> str:
    """표 칸·글상자 안 문단(subList)을 지운 문단 자신의 XML."""
    out, depth, pos = [], 0, 0
    for m in re.finditer(r"<hp:subList\b[^>]*>|</hp:subList>", px):
        if m.group(0).startswith("</"):
            depth -= 1
            if depth == 0:
                pos = m.end()
        else:
            if depth == 0:
                out.append(px[pos:m.start()])
            depth += 1
    out.append(px[pos:])
    return "".join(out)


def own_text(px: str) -> str:
    own = strip_sublists(px)
    parts = re.findall(r"<hp:t(?: [^>]*)?>(.*?)</hp:t>", own, re.S)
    return re.sub(r"<[^>]+>", "", "".join(re.sub(r"<hp:tab\b[^>]*/>", "\t", t) for t in parts))


def h2_number(px: str) -> str | None:
    """kordoc 개조식 장 제목 표(번호 칸 + __kordoc_h2 칸)의 로마 숫자. 번호 칸이 없으면 None."""
    if "__kordoc_h2" not in px:
        return None
    first = re.search(r"<hp:tc\b.*?</hp:tc>", px, re.S)
    texts = re.findall(r"<hp:t(?: [^>]*)?>(.*?)</hp:t>", first.group(0), re.S) if first else []
    num = "".join(texts).strip()
    return num if re.fullmatch(r"[Ⅰ-Ⅹ]+", num) else None


def classify(px: str) -> str:
    if "__std_band" in px or h2_number(px):
        return "장"
    s = own_text(px).lstrip(" \t　")
    if any(t in px for t in OBJECTS):
        return "개체"
    if not s:
        return "빈줄"
    if re.match(r"[Ⅰ-Ⅹ]+\s*[.．]\s*\S", s):
        return "장"
    m = RE_MARK.match(s)
    if m and (m.group(2) or len(s) == 1):
        return MARK_CLASS[m.group(1)]
    return "기타"


def balanced(xml: str, tag: str, start: int) -> int:
    """xml[start] 에서 여는 <tag 의 짝이 닫히는 끝 위치."""
    depth = 0
    for m in re.compile(r"<%s\b|</%s>" % (tag, tag)).finditer(xml, start):
        depth += -1 if m.group(0).startswith("</") else 1
        if depth == 0:
            return m.end()
    raise ValueError(f"{tag} 짝이 맞지 않음")


# ── 서식 목록(header.xml) ──────────────────────────────────────────────────

class Header:
    def __init__(self, xml: str):
        if 'xmlns:hp="' not in xml[:2000]:
            raise ValueError("header.xml 에 hp 이름공간이 없어 문단 여백 두 벌(hp:switch)을 쓸 수 없음")
        self.xml = xml
        self.base, self.next, self.added = {}, {}, {}
        for k in ("charPr", "paraPr", "borderFill"):
            found = re.findall(r'<hh:%s id="(\d+)".*?</hh:%s>' % (k, k), xml, re.S)
            blocks = re.findall(r'<hh:%s id="\d+".*?</hh:%s>' % (k, k), xml, re.S)
            ids = [int(x) for x in found]
            if ids != list(range(ids[0], ids[0] + len(ids))):
                raise ValueError(f"{k} id 가 연속이 아님 — 한/글 순번 규칙(T9)을 지킬 수 없음")
            self.base[k] = dict(zip(found, blocks))
            self.next[k] = ids[-1] + 1
            self.added[k] = []
        self.cache: dict = {}
        self.border = re.search(r"<hh:border [^>]*/>", self.base["paraPr"]["0"]).group(0)

    def _new(self, kind: str, build) -> str:
        nid = str(self.next[kind])
        self.next[kind] += 1
        self.added[kind].append(build(nid))
        return nid

    def font_refs(self, face: str) -> str:
        """fontRef 속성 — 글꼴이 없는 언어 목록에는 끝에 덧붙인다."""
        refs = []
        for lang in LANGS:
            m = re.search(r'(<hh:fontface lang="%s" fontCnt="(\d+)">)(.*?)(</hh:fontface>)' % lang, self.xml, re.S)
            if not m:
                raise ValueError(f"글꼴 목록 {lang} 없음")
            hit = re.search(r'<hh:font id="(\d+)" face="%s"' % re.escape(face), m.group(3))
            if hit:
                fid = hit.group(1)
            else:
                fid = m.group(2)
                font = (f'<hh:font id="{fid}" face="{face}" type="TTF" isEmbedded="0"><hh:typeInfo familyType="FCAT_GOTHIC" '
                        'weight="6" proportion="4" contrast="0" strokeVariation="1" armStyle="1" letterform="1" '
                        'midline="1" xHeight="1"/></hh:font>')
                new = m.group(1).replace(f'fontCnt="{fid}"', f'fontCnt="{int(fid) + 1}"') + m.group(3) + font + m.group(4)
                self.xml = self.xml[:m.start()] + new + self.xml[m.end():]
            refs.append(f'{lang.lower()}="{fid}"')
        return " ".join(refs)

    def char(self, old: str, face: str, pt: float, bold: bool | None) -> str:
        """old 글자 모양을 복제해 글꼴·크기를 바꾸고 장평·상대 크기를 100 으로. bold=None 은 그대로."""
        key = ("c", old, face, pt, bold)
        if key not in self.cache:
            refs = self.font_refs(face)

            def build(nid):
                x = re.sub(r'<hh:charPr id="\d+"', f'<hh:charPr id="{nid}"', self.base["charPr"][old], count=1)
                x = re.sub(r'height="\d+"', f'height="{round(pt * 100)}"', x, count=1)
                x = re.sub(r"<hh:fontRef [^>]*/>", f"<hh:fontRef {refs}/>", x)
                x = re.sub(r"<hh:(ratio|relSz) [^>]*/>", lambda m: "<hh:%s %s/>" % (
                    m.group(1), " ".join(f'{lg.lower()}="100"' for lg in LANGS)), x)
                if bold is False:
                    x = re.sub(r'\s+bold="1"', "", x.replace("<hh:bold/>", ""))
                elif bold and "<hh:bold/>" not in x:  # 한/글 순서: offset·italic 다음
                    x = re.sub(r"(<hh:offset [^>]*/>(?:<hh:italic/>)?)", r"\1<hh:bold/>", x, count=1)
                return x
            self.cache[key] = self._new("charPr", build)
        return self.cache[key]

    def is_bold(self, cid: str) -> bool:
        return "<hh:bold/>" in self.base["charPr"].get(cid, "")

    def para(self, indent_pt: float, ls: int, keep_next: int = 0) -> str:
        key = ("p", indent_pt, ls, keep_next)
        if key not in self.cache:
            def margin(k):  # k=1: HwpUnitChar(pt×100) / k=2: 이전 형식(pt×200)
                v = round(indent_pt * 100 * k)
                return (f'<hh:margin><hc:intent value="{v}" unit="HWPUNIT"/><hc:left value="0" unit="HWPUNIT"/>'
                        '<hc:right value="0" unit="HWPUNIT"/><hc:prev value="0" unit="HWPUNIT"/>'
                        f'<hc:next value="0" unit="HWPUNIT"/></hh:margin><hh:lineSpacing type="PERCENT" value="{ls}" unit="HWPUNIT"/>')

            self.cache[key] = self._new("paraPr", lambda nid: (
                f'<hh:paraPr id="{nid}" tabPrIDRef="0" condense="0" fontLineHeight="0" snapToGrid="1" '
                'suppressLineNumbers="0" checked="0" textDir="LTR"><hh:align horizontal="JUSTIFY" vertical="BASELINE"/>'
                '<hh:heading type="NONE" idRef="0" level="0"/><hh:breakSetting breakLatinWord="KEEP_WORD" '
                f'breakNonLatinWord="KEEP_WORD" widowOrphan="0" keepWithNext="{keep_next}" keepLines="0" '
                'pageBreakBefore="0" lineWrap="BREAK"/><hh:autoSpacing eAsianEng="0" eAsianNum="0"/>'
                f'<hp:switch><hp:case hp:required-namespace="{UNIT_CASE}">{margin(1)}</hp:case>'
                f'<hp:default>{margin(2)}</hp:default></hp:switch>{self.border}</hh:paraPr>'))
        return self.cache[key]

    def fill(self, key: tuple, build) -> str:
        if key not in self.cache:
            self.cache[key] = self._new("borderFill", build)
        return self.cache[key]

    def band_fill(self) -> str:
        return self.fill(("band",), lambda nid: (
            f'<hh:borderFill id="{nid}" threeD="0" shadow="0" centerLine="NONE" breakCellSeparateLine="0">'
            '<hh:slash type="NONE" Crooked="0" isCounter="0"/><hh:backSlash type="NONE" Crooked="0" isCounter="0"/>'
            '<hh:leftBorder type="NONE" width="0.1 mm" color="#000000"/><hh:rightBorder type="NONE" width="0.1 mm" color="#000000"/>'
            '<hh:topBorder type="DOUBLE_SLIM" width="0.5 mm" color="#0000FF"/>'
            '<hh:bottomBorder type="DOUBLE_SLIM" width="0.5 mm" color="#0000FF"/></hh:borderFill>'))

    def dash_fill(self, old: str) -> str:
        """요약 상자: 채움은 두고 테두리만 점선 0.12mm 검정."""
        def build(nid):
            x = re.sub(r'<hh:borderFill id="\d+"', f'<hh:borderFill id="{nid}"', self.base["borderFill"][old], count=1)
            return re.sub(r"<hh:(left|right|top|bottom)Border [^>]*/>",
                          lambda m: f'<hh:{m.group(1)}Border type="DASH" width="0.12 mm" color="#000000"/>', x)
        return self.fill(("dash", old), build)

    def render(self) -> str:
        xml = self.xml
        for kind, box in (("charPr", "charProperties"), ("paraPr", "paraProperties"), ("borderFill", "borderFills")):
            if not self.added[kind]:
                continue
            total = len(self.base[kind]) + len(self.added[kind])
            xml = re.sub(r'<hh:%s itemCnt="\d+"' % box, f'<hh:{box} itemCnt="{total}"', xml, count=1)
            end = xml.index(f"</hh:{box}>")
            xml = xml[:end] + "".join(self.added[kind]) + xml[end:]
        return xml


# ── 문단 고치기 ─────────────────────────────────────────────────────────────

def fix_marker(px: str, cls: str, hd: Header) -> str:
    lv = LEVEL[cls]
    m = RE_T.search(px)
    head = RE_MARK.match(px, m.end())
    px = px[:m.end()] + LEAD[cls] + OUT_MARK[cls] + " " + px[head.end():]
    rest = m.end() + len(LEAD[cls]) + 2
    if px.startswith("</hp:t>", rest):  # 기호만 든 run 이면 다음 글 앞 공백을 지운다
        n = RE_T.search(px, rest)
        if n:
            k = n.end()
            while k < len(px) and px[k] in " \t　":
                k += 1
            px = px[:n.end()] + px[k:]
    bold = None if lv["bold"].get("principle") else False
    if cls == "□" and not any(hd.is_bold(c) for c in re.findall(r'charPrIDRef="(\d+)"', px)):
        bold = True  # □ 는 굵게(17/21). 원고에 굵은 구가 하나도 없을 때만 문단 전체를 굵게

    px = re.sub(r'charPrIDRef="(\d+)"', lambda c: f'charPrIDRef="{hd.char(c.group(1), lv["font"]["principle"], lv["size"]["principle"], bold)}"', px)
    para = hd.para(lv["indent"]["principle"], lv["ls"]["principle"], keep_next=1 if cls == "□" else 0)
    px = re.sub(r'paraPrIDRef="\d+"', f'paraPrIDRef="{para}"', px, count=1)
    return re.sub(r"<hp:linesegarray>.*?</hp:linesegarray>", "", px, flags=re.S)


def band_table(text: str, style: str, hd: Header, tid: int) -> str:
    c = hd.char("0", CHAPTER["font"]["principle"], BAND_PT, False)
    p = hd.para(0, BAND_LS)
    bf, h = hd.band_fill(), 2850
    return (f'<hp:tbl id="{tid}" zOrder="0" numberingType="TABLE" textWrap="TOP_AND_BOTTOM" textFlow="BOTH_SIDES" lock="0" '
            'dropcapstyle="None" pageBreak="CELL" repeatHeader="0" rowCnt="1" colCnt="1" cellSpacing="0" borderFillIDRef="1" noAdjust="1">'
            f'<hp:sz width="{BODY_W}" widthRelTo="ABSOLUTE" height="{h}" heightRelTo="ABSOLUTE" protect="0"/>'
            '<hp:pos treatAsChar="1" affectLSpacing="0" flowWithText="1" allowOverlap="0" holdAnchorAndSO="0" vertRelTo="PARA" '
            'horzRelTo="PARA" vertAlign="TOP" horzAlign="LEFT" vertOffset="0" horzOffset="0"/>'
            '<hp:outMargin left="0" right="0" top="0" bottom="0"/><hp:inMargin left="140" right="140" top="140" bottom="140"/>'
            f'<hp:tr><hp:tc name="__std_band" header="0" hasMargin="0" protect="0" editable="1" dirty="0" borderFillIDRef="{bf}">'
            '<hp:subList id="" textDirection="HORIZONTAL" lineWrap="BREAK" vertAlign="CENTER" linkListIDRef="0" linkListNextIDRef="0" '
            'textWidth="0" textHeight="0" hasTextRef="0" hasNumRef="0">'
            f'<hp:p paraPrIDRef="{p}" styleIDRef="{style}"><hp:run charPrIDRef="{c}"><hp:t>{text}</hp:t></hp:run></hp:p></hp:subList>'
            f'<hp:cellAddr colAddr="0" rowAddr="0"/><hp:cellSpan colSpan="1" rowSpan="1"/><hp:cellSz width="{BODY_W}" height="{h}"/>'
            '<hp:cellMargin left="141" right="141" top="141" bottom="141"/></hp:tc></hp:tr></hp:tbl>')


def fix_chapter(px: str, hd: Header, tid: int) -> str:
    """장 제목(일반 문단 또는 kordoc 개조식 1×3 표)을 위아래 파란 이중선 1칸 표로."""
    if "__std_band" in px:
        return px
    start_tag = re.match(r"<hp:p\b[^>]*>", px).group(0)
    style = re.search(r'styleIDRef="(\d+)"', start_tag)
    num = h2_number(px)
    if num:  # 개조식: 번호 칸 + 제목 칸
        i = px.index("<hp:tbl")
        j = balanced(px, "hp:tbl", i)
        title = re.search(r'name="__kordoc_h2".*?<hp:t(?: [^>]*)?>(.*?)</hp:t>', px[i:j], re.S).group(1).strip()
        px = px[:i] + band_table(f"{num}. {title}", "0", hd, tid) + px[j:]
    else:  # 보고서 프리셋: 일반 문단 → 띠 표를 품은 문단(조판 부호 hp:ctrl 은 둔다)
        text = "".join(re.findall(r"<hp:t(?: [^>]*)?>(.*?)</hp:t>", px, re.S)).strip()
        ctrls = "".join(re.findall(r"<hp:ctrl>.*?</hp:ctrl>", px, re.S))
        tbl = band_table(text, style.group(1) if style else "0", hd, tid)
        px = start_tag + f'<hp:run charPrIDRef="0">{ctrls}{tbl}</hp:run></hp:p>'
    holder = hd.para(0, 100, keep_next=1)
    px = re.sub(r'paraPrIDRef="\d+"', f'paraPrIDRef="{holder}"', px, count=1)
    return re.sub(r'(<hp:p\b[^>]*?)styleIDRef="\d+"', r'\1styleIDRef="0"', px, count=1)


def fix_tables(px: str, hd: Header) -> str:
    """맨 위 표: 요약 상자 점선, 본문 폭 넘으면 줄임, 자료 표(2행 2열 이상)는 글자처럼 취급."""
    px = re.sub(r'(name="__kordoc_summary"[^>]*?borderFillIDRef=")(\d+)"', lambda m: f'{m.group(1)}{hd.dash_fill(m.group(2))}"', px)
    out, pos = [], 0
    for m in re.finditer(r"<hp:tbl\b[^>]*>", px):
        if m.start() < pos:
            continue
        end = balanced(px, "hp:tbl", m.start())
        t = px[m.start():end]
        width = int(re.search(r'<hp:sz width="(\d+)"', t).group(1))
        if width > BODY_W:
            k = BODY_W / width
            t = re.sub(r'(<hp:(?:sz|cellSz) width=")(\d+)"', lambda w: f'{w.group(1)}{round(int(w.group(2)) * k)}"', t)
        rows = int(re.search(r'rowCnt="(\d+)"', m.group(0)).group(1))
        cols = int(re.search(r'colCnt="(\d+)"', m.group(0)).group(1))
        if rows >= 2 and cols >= 2:
            t = re.sub(r'(<hp:pos treatAsChar=")0"', r'\g<1>1"', t, count=1)
        out.append(px[pos:m.start()] + t)
        pos = end
    return "".join(out) + px[pos:]


def blank_para(pt: int, hd: Header) -> str:
    c = hd.char("0", LEVEL["○"]["font"]["principle"], pt, False)
    return f'<hp:p paraPrIDRef="{hd.para(0, BLANK_LS)}" styleIDRef="0"><hp:run charPrIDRef="{c}"/></hp:p>'


def fix_section(sec: str, hd: Header, stats: dict) -> str:
    m = re.search(r"(<hp:pagePr\b[^>]*>\s*)<hp:margin\b[^>]*/>", sec)
    if m:
        mg = {k: round(PAGE["margin_mm"][f"{k}_mm"]["principle"] * MM) for k in ("header", "footer", "left", "right", "top", "bottom")}
        gutter = re.search(r'gutter="(\d+)"', m.group(0)).group(1)
        new = (f'<hp:margin header="{mg["header"]}" footer="{mg["footer"]}" gutter="{gutter}" left="{mg["left"]}" '
               f'right="{mg["right"]}" top="{mg["top"]}" bottom="{mg["bottom"]}"/>')
        sec = sec[:m.start()] + m.group(1) + new + sec[m.end():]
    spans = top_paras(sec)
    out, pos, prev, prev_blank = [], 0, None, False
    for a, b in spans:
        px, cls = sec[a:b], classify(sec[a:b])
        lead = sec[pos:a]
        if cls in BODY:
            pt = blank_pt(prev, cls)
            if pt and not prev_blank:
                lead += blank_para(pt, hd) + "\n  "
                stats["빈 줄"] += 1
            px = fix_marker(px, cls, hd)
            stats["본문 문단"] += 1
        elif cls == "장" and "__std_band" not in px:
            tid = 9800000 + stats["장 띠"]
            while f'id="{tid}"' in sec:
                tid += 1000
            px = fix_chapter(px, hd, tid)
            stats["장 띠"] += 1
        if cls == "개체":
            fixed = fix_tables(px, hd)
            stats["표"] += fixed != px
            px = fixed
        out.append(lead + px)
        pos = b
        if cls == "빈줄":
            prev_blank = True
        else:
            prev, prev_blank = cls, False
    return "".join(out) + sec[pos:]


def fix(src: Path, dst: Path) -> dict:
    src, dst = Path(src), Path(dst)
    stats = {"본문 문단": 0, "빈 줄": 0, "장 띠": 0, "표": 0}
    with zipfile.ZipFile(src) as z:
        infos = z.infolist()
        data = {i.filename: z.read(i.filename) for i in infos}
    hd = Header(data["Contents/header.xml"].decode("utf-8"))
    for name in sorted(n for n in data if re.fullmatch(r"Contents/section\d+\.xml", n)):
        data[name] = fix_section(data[name].decode("utf-8"), hd, stats).encode("utf-8")
    data["Contents/header.xml"] = hd.render().encode("utf-8")
    fd, tmp = tempfile.mkstemp(suffix=".hwpx", dir=str(dst.parent))
    os.close(fd)
    try:
        with zipfile.ZipFile(tmp, "w") as z:
            for i in infos:  # 순서·압축 방식 그대로(mimetype 은 첫 항목, 무압축)
                z.writestr(i, data[i.filename], compress_type=i.compress_type)
        os.replace(tmp, dst)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    return stats


def main() -> int:
    for s in (sys.stdout, sys.stderr):
        s.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="kordoc HWPX → 정부 보고서 표준 보정")
    ap.add_argument("src")
    ap.add_argument("-o", "--output", help="출력 HWPX (기본: 입력 덮어쓰기)")
    args = ap.parse_args()
    dst = Path(args.output or args.src)
    stats = fix(Path(args.src), dst)
    print("[std_fix] " + " · ".join(f"{k} {v}" for k, v in stats.items()) + f" → {dst}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
