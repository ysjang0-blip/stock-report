"""판정 규칙 회귀 테스트 — 실제 리포트 문구에서 뽑은 사례들.

실행: python -m pytest tests  (pytest가 없으면: python tests/test_rules.py)
규칙(src/pdf_changes.py 등)을 고친 뒤 반드시 돌려서 기존 사례가 깨지지 않았는지 확인한다.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import editions  # noqa: E402
import monitor  # noqa: E402
import pdf_changes as pc  # noqa: E402
from fetch_brokers import _fix_ocr, kb_name_title  # noqa: E402
from textclean import ko_en  # noqa: E402
from common import soup  # noqa: E402
import requests  # noqa: E402

# (문구, 이번 목표가, 기대 방향, 기대 직전 목표가)
TARGET_CASES = [
    ("BUY (M) 목표주가 265,000원 (M) 직전 목표주가 265,000원 현재주가", 265000, "=", 265000),       # 유안타
    ("Buy (유지) 목표주가 (상향) 400,000 원 현재주가 308,500 원", 400000, "▲", None),               # LS
    ("BUY (유지) 목표주가(12M) 380,000원(상향) 현재주가(10.06)", 380000, "▲", None),                 # 하나
    ("Buy (유지) 목표주가(유지): 110,000원 현재 주가(10/7) 72,100원", 110000, "=", 110000),          # 한화
    ("목표주가 30.5->38만원으로 상향 조정", 380000, "▲", 305000),                                    # 하나
    ("목표주가는 기존 100,000원에서 90,000원으로 10.0% 하향 한다", 90000, "▼", 100000),             # 하나
    ("BUY 유지 TP 370,000원 유지 ... 목표주가 370,000원으로 하향조정 투자의견 Buy 및 목표주가는 "
     "370,000원으로 -5.1% 하향조정(기존 390,000원).", 370000, "▼", 390000),                         # 교보: 표지≠본문
    ("목표주가 500,000원으로 16.7% 하향: 3분기 파업과 원화 강세", 500000, "▼", None),               # 삼성(소수점)
    ("신규 기존 증감 투자의견 BUY BUY 목표주가 80,000 80,000 0.0%", 80000, "=", 80000),             # 삼성 변경표
    ("투자의견 BUY 매수, 유지 6개월 목표주가 23,000 상향 현재주가", 23000, "▲", None),              # 대신
    ("투자의견 ‘매수’, 목표주가 213,000 원 제시 ... 커버리지를 개시한다", 213000, "N", None),       # SK 신규
    ("매수(유지) 목표주가: 610,000 원(유지) 현재주가: 276,000 원", 610000, "=", 610000),            # SK
]

# (문구, 기대 의견 변동)
OPINION_CASES = [
    ("Hold (하향) 목표주가(하향): 110,000원", "▼"),                         # 한화 롯데칠성
    ("투자의견 BUY(상향) 목표주가 120,000원(상향)", "▲"),                   # 유진
    ("투자의견 Hold로 하향, 목표주가는 23,000원 유지", "▼"),                # iM HMM
    ("BUY(Maintain) 목표주가: 120,000원", "="),                             # 키움
    ("신규 기존 증감 투자의견 BUY HOLD 목표주가 500,000 400,000 25.0%", "▲"),  # 삼성 변경표
    ("매수(신규편입) 목표주가: 213,000 원(신규편입)", "N"),                 # SK
]


def test_target_change():
    for text, target, sym, prev in TARGET_CASES:
        got = pc.target_change_detail(text, target)
        assert got[0] == sym, (text, got)
        if prev is not None:
            assert got[1] == prev, (text, got)


def test_opinion_change():
    for text, sym in OPINION_CASES:
        assert pc.opinion_change(text) == sym, (text, pc.opinion_change(text))


def test_target_pct_and_find():
    assert pc.target_pct("목표주가 23,000원으로 상향 (기존 대비 +35%)") == 35.0
    assert pc.target_pct("목표주가 500,000원으로 16.7% 하향") == -16.7
    assert pc.find_target("투자의견 Buy 및 목표주가 58,000원 유지") == 58000
    assert pc.find_target("투자의견 BUY, 적정주가 27만원으로 상향") == 270000
    assert pc.find_opinion("투자의견 매수와 목표주가 115,000원을 유지한다") == "매수"


def test_editions_carry_over():
    st = {"start": None, "ids": {}}
    R = lambda i, d: {"ids": [i], "date": d}
    a = editions.select([R("a", "2026-10-07")], st, "2026-10-07")
    st = editions.mark(st, a, "2026-10-07")
    # 같은 날 저녁 보충판: 아침 것 + 새 것 모두
    b = editions.select([R("a", "2026-10-07"), R("b", "2026-10-07")], st, "2026-10-07")
    assert [r["ids"][0] for r in b] == ["a", "b"]
    st = editions.mark(st, b, "2026-10-07")
    # 다음 날: 전날 늦게 올라온 c는 이월, 이미 실린 a·b는 제외
    c = editions.select([R("a", "2026-10-07"), R("c", "2026-10-07"), R("d", "2026-10-08")], st, "2026-10-08")
    assert [(r["ids"][0], r["carried"]) for r in c] == [("c", True), ("d", False)]


def test_monitor_warnings():
    z = {"hankyung": 0, "naver": 0, "included": 0, "carried": 0, "pdf_read": 0, "pdf_judged": 0}
    assert monitor.check(z, "2026-10-08", "main")          # 평일 0건 → 경고
    assert not monitor.check(z, "2026-10-09", "main")      # 한글날 0건 → 정상
    assert not monitor.check(z, "2026-10-10", "main")      # 토요일 0건 → 정상
    assert monitor.check({**z, "naver": 40, "included": 40, "pdf_read": 38}, "2026-10-08", "main")  # 한경만 0
    assert monitor.check({**z, "brokers": {"NH투자증권": "오류: Timeout"}}, "2026-10-10", "main")


def test_ocr_fix():
    assert _fix_ocr("3026 영업이익 186먹원, 30268 증믹") == "3Q26 영업이익 186억원, 3Q26E 증익"
    assert _fix_ocr("2026년 1,300") == "2026년 1,300"



def test_only_korean_english():
    # 한자·일본어·러시아어 등 다른 나라 글자는 지운다
    assert ko_en("美 관세 영향, 中國 수요 회복") == "관세 영향, 수요 회복"
    assert ko_en("목표주가 ターゲット 53,000원") == "목표주가 53,000원"
    assert ko_en("Сбер 투자의견 Buy") == "투자의견 Buy"
    # 전각 영문·숫자는 보통 글자로, 악센트는 떼고 남긴다
    assert ko_en("ＳＫ하이닉스 ８０％") == "SK하이닉스 80%"
    assert ko_en("Café 3Q26 Review: It ain’t over") == "Cafe 3Q26 Review: It ain’t over"
    # 한글·영어·숫자와 우리가 쓰는 기호·이모지·줄바꿈은 그대로
    keep = "📊 기업리포트 요약 (총 3건)\n\n▼ 목표가 하향 (2)\n현대해상 ▼-16% · ㆍ ← → ◆ ★ ⚠ – — … ■ ‣"
    assert ko_en(keep) == keep
    assert ko_en(None) is None and ko_en(53000) == 53000



def _resp(body, ctype):
    r = requests.Response()
    r._content, r.headers["Content-Type"] = body, ctype
    return r


def test_soup_uses_declared_charset():
    # 한경은 meta 없이 헤더로만 UTF-8을 알려준다 → 추측(가끔 카자흐어 방식으로 오판)하지 않고 헤더를 따른다
    html = "<table><tr><td>삼성화재(000810)</td><td>메리츠증권</td></tr></table>"
    assert soup(_resp(html.encode("utf-8"), "text/html; charset=UTF-8")).get_text() == "삼성화재(000810)메리츠증권"
    assert soup(_resp(html.encode("cp949"), "text/html; charset=euc-kr")).get_text() == "삼성화재(000810)메리츠증권"
    assert soup(_resp(html.encode("utf-8"), "text/html")).get_text() == "삼성화재(000810)메리츠증권"   # 헤더 없으면 UTF-8 우선


def test_kb_industry_report_name():
    # KB 목록의 제목은 보통 '종목명 (코드)'. 산업·IPO 리포트는 제목이 종목명이 아니라 코드로 이름을 찾는다(2026-11-17·20 사례)
    names = {"018260": "삼성에스디에스", "003490": "대한항공", "005930": "삼성전자"}.get
    lookup = lambda c: names(c, "")
    stock = {"stkCd": "018260", "docTitle": "삼성에스디에스 (018260)", "docTitleSub": "AI가 만드는 수주"}
    assert kb_name_title(stock, lookup) == ("삼성에스디에스", "AI가 만드는 수주", False)
    ind = {"stkCd": "018260", "docTitle": "IT서비스 (451020)", "indName": "IT서비스",
           "docTitleSub": "[2027 전망] AI팩토리, 현실화되면 늦다"}
    assert kb_name_title(ind, lookup) == ("삼성에스디에스", "[산업: IT서비스] [2027 전망] AI팩토리, 현실화되면 늦다", True)
    ind2 = {"stkCd": "005930", "docTitle": "반도체", "indName": "반도체", "docTitleSub": "비관은 정점"}
    assert kb_name_title(ind2, lookup) == ("삼성전자", "[산업: 반도체] 비관은 정점", True)
    ipo = {"stkCd": "0103V0", "docTitle": "KB IPO Brief", "docTitleSub": "케이엠에프: 고수익 발효사업에서"}
    assert kb_name_title(ipo, lookup) == ("케이엠에프", "케이엠에프: 고수익 발효사업에서", False)   # 상장 전이라 네이버에 없음


def test_alphanumeric_stock_code():
    # 신규 상장 종목은 영문이 섞인 코드(예: 아로마티카 0015N0)를 쓴다. 숫자 6자리만 받으면 리포트가 빠진다(2026-12-04 한경)
    import re
    from bs4 import BeautifulSoup
    import fetch_hankyung
    from common import CODE
    for code in ("005930", "0015N0", "0103V0"):
        assert re.fullmatch(CODE, code)
    for bad in ("2026", "12345", "1234567", "ABCDEF", "abc123"):
        assert not re.fullmatch(CODE, bad)
    tr = BeautifulSoup(
        "<table><tr><td>2026-12-04</td><td><a href='/analysis/downpdf?report_idx=1'>"
        "아로마티카(0015N0) [탐방노트] 제품과 채널의 동반 확장</a></td><td>0</td><td>없음</td>"
        "<td>홍길동</td><td>상상인증권</td></tr></table>", "html.parser").tr
    p = fetch_hankyung._parse_row(tr)
    assert (p["name"], p["code"], p["title"]) == ("아로마티카", "0015N0", "[탐방노트] 제품과 채널의 동반 확장")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
