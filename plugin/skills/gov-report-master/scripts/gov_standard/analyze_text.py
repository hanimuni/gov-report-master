"""문체·어휘·구성을 센다. 사용: python -I analyze_text.py
출력(evidence/): endings.csv, ending_words.csv, pairs.csv, style_misc.csv, structure.csv
- 문체(endings·ending_words·pairs·style_misc)는 세부기준만, 구성(structure)은 전 층위.
- 기관 단위로 센다: 같은 값을 쓰는 기관 수를 함께 적는다.
"""
import csv
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from common import EV, DROP, is_detail, kept, paragraphs  # noqa: E402

ITEM = {"□", "○", "-", "·", "※", "*", "원문자", "●", "◇", "◈", "▶"}
TAIL = re.compile(r"[\s\*＊’'\"”)\]）】>〉.,;:·…]+$")
HANGUL_END = re.compile(r"([가-힣]+)$")

# 같은 뜻의 긴 꼴과 짧은 꼴(캡틴 예시 + 정부 보고서 관용 비교 후보)
PAIRS = [
    ("일치하지 않", "불일치"), ("필요가 있", "필요"), ("필요함", "필요"), ("할 예정", "예정"),
    ("추진할 계획", "추진 계획"), ("하고자 함", "추진"), ("하지 못하", "미흡"), ("충분하지 않", "미흡"),
    ("부족한 상황", "부족"), ("할 수 없", "불가"), ("어려운 상황", "곤란"), ("우려가 있", "우려"),
    ("고려할 필요", "고려 필요"), ("검토할 필요", "검토 필요"), ("확대할 계획", "확대"),
    ("에 대한", "대상"), ("을 통해", "통해"), ("하도록 함", "추진"), ("하여야 함", "해야"),
    ("되어야 함", "필요"), ("있는 것으로 나타", "나타남"), ("것으로 보임", "전망"), ("것으로 판단", "판단"),
    ("하였음", "함"), ("하였다", "함"), ("입니다", "임"), ("습니다", "음"),
]


def ending(text: str) -> tuple[str, str]:
    """(분류, 끝 어절) — 분류: 서술형/음·함·임/명사형/기타"""
    t = TAIL.sub("", text)
    if re.search(r"(습니다|니다|었다|였다|한다|된다|이다|있다|없다|했다|겠다)$", t) or re.search(r"다$", t):
        return "서술형", t[-4:]
    m = HANGUL_END.search(t)
    if not m:
        return "기타", t[-4:]
    word = m.group(1)
    if word not in NOUN_EXC and re.search(r"(함|됨|임|있음|없음|았음|었음|였음|겠음|짐|줌)$", word):
        return "음·함·임", word[-3:]
    return "명사형", word[-6:]


NOUN_EXC = {"포함", "다음", "처음", "마음", "소음", "지임", "협함"}


def main():
    rows = kept()
    end_rows, word_docs, word_ag, word_cnt = [], defaultdict(set), defaultdict(set), Counter()
    pair_rows = {p: [0, 0, set(), set()] for p in PAIRS}
    misc_rows, struct_rows = [], []
    for r in rows:
        path, fmt, ag = r["경로"], r["형식"], r["기관"]
        paras = list(paragraphs(path, fmt))
        text_all = "\n".join(t for _, t, _ in paras)
        # 구성(전 층위)
        chapters = [re.sub(r"\s+", " ", t)[:30] for c, t, _ in paras if c == "장"]
        struct_rows.append({
            "경로": path, "기관": ag, "분석층위": r["분석층위"], "유형": r["유형"], "형식": fmt,
            "장수": len(chapters), "장제목": " | ".join(dict.fromkeys(chapters))[:400],
            "요약상자": int(bool(re.search(r"◈|【\s*요\s*약|<\s*요\s*약|요약\s*$", text_all, re.M))),
            "붙임": int(bool(re.search(r"^\s*[<〈\[]?\s*붙임", text_all, re.M))),
            "참고": int(bool(re.search(r"^\s*[<〈\[]?\s*참고\s*\d", text_all, re.M))),
            "목차": int(bool(re.search(r"^\s*(목\s*차|순\s*서)\s*$", text_all, re.M))),
        })
        if not is_detail(r):
            continue
        # 끝맺음(항목 문단, 표 제외)
        c = Counter()
        period = 0
        items = [(cls, t) for cls, t, z in paras if cls in ITEM and z != "표" and len(t) > 6]
        for cls, t in items:
            kind, word = ending(t)
            c[kind] += 1
            period += t.rstrip().endswith(".")
            if kind in ("명사형", "음·함·임"):
                key = f"{kind}:{word}"
                word_cnt[key] += 1
                word_docs[key].add(path)
                word_ag[key].add(ag)
        n = max(1, len(items))
        end_rows.append({"경로": path, "기관": ag, "형식": fmt, "항목수": len(items),
                         **{k: round(c[k] / n, 3) for k in ("명사형", "음·함·임", "서술형", "기타")},
                         "마침표": round(period / n, 3)})
        # 긴 꼴 / 짧은 꼴
        for p in PAIRS:
            a, b = text_all.count(p[0]), text_all.count(p[1])
            pair_rows[p][0] += a
            pair_rows[p][1] += b
            if a:
                pair_rows[p][2].add(ag)
            if b:
                pair_rows[p][3].add(ag)
        # 기타 표기
        circ = [t for cls, t, z in paras if cls == "○" and z == "본문"]
        misc_rows.append({
            "경로": path, "기관": ag, "형식": fmt,
            "○라벨비율": round(sum(bool(re.match(r"^[○ㅇ◦]\s*\(", t)) for t in circ) / max(1, len(circ)), 3),
            "연도_따옴표": len(re.findall(r"[’']\d{2}(?:년|\.|~|\s|$)", text_all)),
            "연도_네자리": len(re.findall(r"(?<!\d)20\d{2}년", text_all)),
            "법령괄호「」": text_all.count("「"),
            "작은따옴표‘’": text_all.count("‘"),
            "화살표→": text_all.count("→") + text_all.count("⇒"),
            "및": len(re.findall(r"\s및\s", text_all)),
            "등": len(re.findall(r"\s등(?:\s|$|을|의|에|이)", text_all)),
            "%p": text_all.count("%p"),
            "글자수": len(re.sub(r"\s", "", text_all)),
        })
    detail_ag = {r["기관"] for r in rows if is_detail(r)}
    write("endings.csv", end_rows)
    write("ending_words.csv", sorted(
        ({"끝말": w, "횟수": word_cnt[w], "문서수": len(word_docs[w]), "기관수": len(word_ag[w]), "기관분모": len(detail_ag)}
         for w in word_cnt if word_cnt[w] >= 5), key=lambda d: -d["횟수"]))
    write("pairs.csv", [{"긴꼴": p[0], "짧은꼴": p[1], "긴꼴_횟수": v[0], "짧은꼴_횟수": v[1],
                         "긴꼴_기관수": len(v[2]), "짧은꼴_기관수": len(v[3]), "기관분모": len(detail_ag)}
                        for p, v in pair_rows.items()])
    write("style_misc.csv", misc_rows)
    write("structure.csv", struct_rows)
    write("dedupe.csv", [{"뺀 경로": k, "사유": v} for k, v in DROP.items()])
    print(f"docs={len(rows)} detail_docs={len(end_rows)} detail_agencies={len(detail_ag)}")


def write(name, rows):
    with open(EV / name, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


if __name__ == "__main__":
    main()
