import os
import re
import json
import urllib.request
import urllib.parse
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
import yfinance as yf

KST = timezone(timedelta(hours=9))
NOW = datetime.now(KST).isoformat(timespec="seconds")
DATA_DIR = "data"
os.makedirs(DATA_DIR, exist_ok=True)

# 1. 글로벌 8대 지수 (1996~현재, 월별 종가)
INDICES_GLOBAL = {
    "KOSPI": "^KS11",
    "KOSDAQ": "^KQ11",
    "KODEX200": "069500.KS",
    "SP500": "^GSPC",
    "NASDAQ": "^IXIC",
    "DOW": "^DJI",
    "NIKKEI225": "^N225",
    "TAIEX": "^TWII",
    "SHANGHAI": "000001.SS",
    "HSI": "^HSI",
    "EUROSTOXX50": "^STOXX50E",
    "DAX": "^GDAXI",
}

# 1-B. 글로벌 14대 주요 증시 일간 현황 (한국 · 미국 · 아시아 · 유럽)
GLOBAL_MARKET_SPECS = [
    ("한국", "🇰🇷", "코스피 (KOSPI)", "^KS11", "https://finance.naver.com/sise/sise_index.naver?code=KOSPI"),
    ("한국", "🇰🇷", "코스닥 (KOSDAQ)", "^KQ11", "https://finance.naver.com/sise/sise_index.naver?code=KOSDAQ"),
    ("미국", "🇺🇸", "S&P 500", "^GSPC", "https://m.stock.naver.com/worldstock/index/.INX/total"),
    ("미국", "🇺🇸", "나스닥 종합", "^IXIC", "https://m.stock.naver.com/worldstock/index/.IXIC/total"),
    ("미국", "🇺🇸", "다우존스 (DJIA)", "^DJI", "https://m.stock.naver.com/worldstock/index/.DJI/total"),
    ("미국", "🇺🇸", "필라델피아 반도체", "^SOX", "https://m.stock.naver.com/worldstock/index/.SOX/total"),
    ("아시아", "🇯🇵", "일본 닛케이 225", "^N225", "https://m.stock.naver.com/worldstock/index/.N225/total"),
    ("아시아", "🇹🇼", "대만 가권 (TAIEX)", "^TWII", "https://m.stock.naver.com/worldstock/index/.TWII/total"),
    ("아시아", "🇨🇳", "중국 상하이종합", "000001.SS", "https://m.stock.naver.com/worldstock/index/.SSEC/total"),
    ("아시아", "🇭🇰", "홍콩 항셍 (HSI)", "^HSI", "https://m.stock.naver.com/worldstock/index/.HSI/total"),
    ("아시아", "🇮🇳", "인도 니프티 50", "^NSEI", "https://m.stock.naver.com/worldstock/index/.NSEI/total"),
    ("유럽", "🇪🇺", "유로스톡스 50", "^STOXX50E", "https://m.stock.naver.com/worldstock/index/.STOXX50E/total"),
    ("유럽", "🇩🇪", "독일 DAX", "^GDAXI", "https://m.stock.naver.com/worldstock/index/.GDAXI/total"),
    ("유럽", "🇬🇧", "영국 FTSE 100", "^FTSE", "https://m.stock.naver.com/worldstock/index/.FTSE/total"),
]

# 2. 주식 vs 채권 vs 원자재 vs 금 (정규화 비교용)
ASSET_COMPARE = {
    "STOCK_SPY": "SPY",
    "BOND_TLT": "TLT",
    "COMMODITY_PDBC": "PDBC",
    "GOLD_GLD": "GLD",
    "OIL_WTI": "CL=F",
    "COPPER": "HG=F",
}

# 3. 30년 주요 매크로 이벤트 마커
EVENTS_30Y = [
    {"date": "1997-11", "label": "IMF 외환위기", "note": "아시아 외환위기·환율 급등, 코스피 -75%"},
    {"date": "2000-03", "label": "닷컴버블 붕괴", "note": "기술주 급락 및 밸류에이션 조정"},
    {"date": "2008-09", "label": "글로벌 금융위기", "note": "리먼 파산·신용 경색, 전 자산 동반 하락"},
    {"date": "2011-08", "label": "美 신용등급 강등", "note": "미국 강등 및 유럽 재정위기"},
    {"date": "2018-10", "label": "미중 무역분쟁", "note": "관세 갈등 및 연준 긴축"},
    {"date": "2020-03", "label": "코로나19 쇼크", "note": "제로금리·무제한 양적완화(QE) 피벗"},
    {"date": "2022-01", "label": "인플레 금리인상기", "note": "연준 급격한 긴축, 주식·채권 동반 약세"},
    {"date": "2023-05", "label": "AI 인프라 사이클", "note": "반도체·데이터센터·전력 투자 확대"},
]

# 4. 비트코인 4대 반감기
BTC_HALVINGS = [
    {"date": "2012-11", "label": "1차 반감기", "note": "블록 보상 50 → 25 BTC"},
    {"date": "2016-07", "label": "2차 반감기", "note": "블록 보상 25 → 12.5 BTC"},
    {"date": "2020-05", "label": "3차 반감기", "note": "블록 보상 12.5 → 6.25 BTC"},
    {"date": "2024-04", "label": "4차 반감기", "note": "블록 보상 6.25 → 3.125 BTC"},
]

# 5. 경제 유튜브 공식 RSS 채널 목록 (API 키 불필요)
YOUTUBE_CHANNELS = [
    {"name": "삼프로TV", "channel_id": "UChlv4GSd7OQl3js-jkLOnFA"},
    {"name": "언더스탠딩", "channel_id": "UCIUni4ScRp4mqPXsxy62L5w"},
    {"name": "김작가TV", "channel_id": "UCvil4OAt-zShzkKHsg9EQAw"},
]

# 6. 증권사 리서치/산업별 Google News RSS 쿼리
RESEARCH_QUERIES = [
    ("반도체·AI 리포트", "증권사 리포트 반도체 HBM 엔비디아 삼성전자 하이닉스"),
    ("전력·에너지 리포트", "증권사 리포트 전력기기 변압기 원전 SMR 블룸에너지"),
    ("조선·방산·우주 리포트", "증권사 리포트 조선 한화오션 방산 한화에어로스페이스"),
    ("보안·로봇·바이오 리포트", "증권사 리포트 사이버보안 로봇 휴머노이드 바이오 제약"),
    ("거시·금리·배당·ETF 리포트", "증권사 리포트 금리 환율 유동성 배당 ETF 전망"),
]

# 7. 관제센터 오늘의 핵심 마켓 뉴스 TOP 3 (주식 · 채권/금리 · 원자재/원유)
TOP3_NEWS_QUERIES = [
    ("주식·증시", "미국 증시 코스피 반도체 시황 마감", "코스피"),
    ("채권·금리", "미국 국채 금리 연준 FOMC 채권", "미국 국채 금리"),
    ("원자재·원유", "국제유가 WTI 금값 구리 원자재 환율", "WTI 원유"),
]

# 19대 산업 자동 분류 키워드
DOMAIN_KEYWORDS = {
    1: ["보안", "사이버", "해킹", "양자암호", "PQC", "지니언스", "안랩", "팔로알토", "크라우드"],
    2: ["의료AI", "루닛", "뷰노", "오가노이드", "신약개발", "디지털헬스"],
    3: ["전력", "변압기", "에너지", "원전", "SMR", "블룸", "연료전지", "태양광", "데이터센터", "HD현대일렉", "효성중공업", "두산에너", "LS일렉"],
    4: ["반도체", "HBM", "엔비디아", "NVDA", "삼성전자", "하이닉스", "TSMC", "ASML", "브로드컴", "AMD", "메모리", "파운드리"],
    5: ["빅테크", "클라우드", "마이크로소프트", "구글", "아마존", "메타", "오라클", "팔란티어", "AI 에이전트", "오픈AI", "앤트로픽", "소프트웨어"],
    6: ["2차전지", "배터리", "전기차", "리튬", "전고체", "에코프로", "LG에너지", "삼성SDI"],
    7: ["로봇", "휴머노이드", "레인보우", "로보티즈", "자율주행", "피지컬 AI", "현대차"],
    8: ["바이오", "제약", "비만치료", "임상", "FDA", "삼성바이오", "셀트리온", "일라이릴리"],
    9: ["방산", "우주", "위성", "로켓", "한화에어로", "LIG넥스원", "현대로템", "스페이스X"],
    10: ["조선", "LNG선", "해양플랜트", "선박엔진", "한화오션", "HD현대중공업", "삼성중공업", "MRO"],
    11: ["리츠", "REIT", "부동산", "리얼티인컴", "임대"],
    12: ["채권", "국채", "금리", "연준", "FOMC", "파월", "기준금리", "TLT"],
    13: ["금값", "금현물", "골드", "GLD", "안전자산", "귀금속"],
    14: ["원자재", "구리", "원유", "유가", "은값", "희토류", "OPEC"],
    15: ["ETF", "S&P500", "나스닥", "VOO", "QQQ", "지수투자"],
    16: ["배당", "커버드콜", "주주환원", "자사주", "밸류업", "SCHD", "JEPI", "JEPQ", "월배당"],
    17: ["성장주", "테슬라", "애플", "넷플릭스", "모멘텀", "기술주"],
    18: ["연금저축", "IRP", "ISA", "절세", "직투", "환헤지"],
    19: ["시황", "폭락", "조정", "매수", "매도", "유동성", "환율", "코스피", "증시", "비트코인", "자산배분"],
}

SEARCH_KEYWORD_HINTS = [
    ("삼성전자", "삼성전자"), ("하이닉스", "SK하이닉스"), ("엔비디아", "NVDA"), ("나스닥", "QQQ"),
    ("S&P500", "VOO"), ("코스피", "KODEX 200"), ("반도체", "SMH"), ("금리", "TLT"),
    ("국채", "TLT"), ("연준", "TLT"), ("FOMC", "TLT"), ("유가", "WTI 원유"),
    ("원유", "WTI 원유"), ("금값", "GLD"), ("구리", "구리"), ("환율", "원달러 환율"),
    ("비트코인", "IBIT"), ("조선", "한화오션"), ("방산", "한화에어로스페이스"),
    ("전력", "HD현대일렉트릭"), ("테슬라", "TSLA"), ("애플", "AAPL"), ("마이크로소프트", "MSFT"),
]


def extract_search_keyword(title, fallback):
    for hint, kw in SEARCH_KEYWORD_HINTS:
        if hint.lower() in (title or "").lower():
            return kw
    return fallback


def tag_domains(text):
    t = (text or "").lower()
    matched = []
    for dno, kws in DOMAIN_KEYWORDS.items():
        if any(kw.lower() in t for kw in kws):
            matched.append(dno)
    return matched if matched else [19]


def fetch_monthly_closes(ticker, start="1996-01-01"):
    try:
        df = yf.download(ticker, start=start, interval="1mo", progress=False, auto_adjust=True, timeout=10)
        if df is None or df.empty:
            return []
        closes = df["Close"].squeeze().dropna()
        return [{"date": idx.strftime("%Y-%m"), "close": round(float(val), 2)} for idx, val in closes.items()]
    except Exception as e:
        print(f"[WARN] {ticker} failed: {e}")
        return []


def fetch_quote_with_trends(tickers):
    """최근 유효 종가 + 1일(1D)/1주(5D)/1개월(20D) 변화율(%) 동시 계산"""
    if isinstance(tickers, str):
        tickers = [tickers]
    for tk in tickers:
        try:
            df = yf.download(tk, period="2mo", interval="1d", progress=False, auto_adjust=False, timeout=10)
            if df is None or df.empty:
                df = yf.Ticker(tk).history(period="2mo")
            if df is None or df.empty:
                continue
            closes = df["Close"].squeeze().dropna()
            if len(closes) == 0:
                continue
            cur = float(closes.iloc[-1])
            prev1 = float(closes.iloc[-2]) if len(closes) >= 2 else cur
            prev5 = float(closes.iloc[-6]) if len(closes) >= 6 else float(closes.iloc[0])
            prev20 = float(closes.iloc[-21]) if len(closes) >= 21 else float(closes.iloc[0])

            chg1d = round(((cur - prev1) / prev1 * 100.0), 2) if prev1 else 0.0
            chg1w = round(((cur - prev5) / prev5 * 100.0), 2) if prev5 else 0.0
            chg1m = round(((cur - prev20) / prev20 * 100.0), 2) if prev20 else 0.0
            last_date = closes.index[-1].strftime("%Y-%m-%d")
            return {
                "ticker": tk,
                "price": cur,
                "prev": prev1,
                "changePct": chg1d,
                "chg1w": chg1w,
                "chg1m": chg1m,
                "date": last_date,
            }
        except Exception as e:
            print(f"[WARN] quote trend {tk} failed: {e}")
    return None


def fetch_fred_csv(series_id, timeout=6):
    url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}"
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Accept": "text/csv,text/plain,*/*",
    }
    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            lines = resp.read().decode("utf-8").strip().splitlines()
        out = []
        for line in lines[1:]:
            parts = line.split(",")
            if len(parts) == 2 and parts[1] not in ("", "."):
                out.append({"date": parts[0], "value": round(float(parts[1]), 2)})
        if out:
            return out[-60:], None
        return [], "empty"
    except Exception as e:
        print(f"[WARN] FRED {series_id} failed ({timeout}s): {e}")
        return [], str(e)


def fetch_youtube_rss(channel):
    url = f"https://www.youtube.com/feeds/videos.xml?channel_id={channel['channel_id']}"
    items = []
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            xml_bytes = resp.read()
        root = ET.fromstring(xml_bytes)
        ns = {"atom": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015"}
        for entry in root.findall("atom:entry", ns)[:10]:
            title = entry.findtext("atom:title", default="", namespaces=ns).strip()
            link_el = entry.find("atom:link", ns)
            link = link_el.attrib.get("href", "") if link_el is not None else ""
            pub = entry.findtext("atom:published", default="", namespaces=ns)[:10]
            vid = entry.findtext("yt:videoId", default="", namespaces=ns)
            if title and link:
                items.append({
                    "channel": channel["name"],
                    "title": title,
                    "url": link,
                    "videoId": vid,
                    "date": pub,
                    "domains": tag_domains(title),
                })
    except Exception as e:
        print(f"[WARN] YouTube RSS {channel['name']} failed: {e}")
    return items


def fetch_google_news_rss(category, query, limit=8):
    encoded = urllib.parse.quote(query)
    url = f"https://news.google.com/rss/search?q={encoded}&hl=ko&gl=KR&ceid=KR:ko"
    items = []
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            xml_bytes = resp.read()
        root = ET.fromstring(xml_bytes)
        for item in root.findall(".//item")[:limit]:
            title = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            pub_raw = (item.findtext("pubDate") or "").strip()
            source = (item.findtext("source") or "경제뉴스").strip()
            clean_title = re.sub(r"\s*-\s*[^-]+$", "", title).strip() or title
            if clean_title and link:
                items.append({
                    "category": category,
                    "source": source,
                    "title": clean_title,
                    "url": link,
                    "date": pub_raw[:16],
                    "domains": tag_domains(clean_title + " " + category),
                })
    except Exception as e:
        print(f"[WARN] Research RSS {category} failed: {e}")
    return items


def build_top3_news():
    top3 = []
    with ThreadPoolExecutor(max_workers=3) as ex:
        futs = [(cat, fb, ex.submit(fetch_google_news_rss, cat, q, 3)) for cat, q, fb in TOP3_NEWS_QUERIES]
        for cat, fb, f in futs:
            items = f.result()
            if items:
                it = items[0]
                top3.append({
                    "category": cat,
                    "title": it["title"],
                    "source": it["source"],
                    "date": it["date"],
                    "url": it["url"],
                    "searchKeyword": extract_search_keyword(it["title"], fb),
                })
    return top3


def build_media_research():
    yt_all = []
    res_all = []
    with ThreadPoolExecutor(max_workers=6) as ex:
        yt_futs = [ex.submit(fetch_youtube_rss, ch) for ch in YOUTUBE_CHANNELS]
        res_futs = [ex.submit(fetch_google_news_rss, cat, q, 8) for cat, q in RESEARCH_QUERIES]
        for f in yt_futs:
            yt_all.extend(f.result())
        for f in res_futs:
            res_all.extend(f.result())

    yt_all.sort(key=lambda x: x.get("date", ""), reverse=True)

    payload = {
        "updatedAt": NOW,
        "youtube": yt_all[:30],
        "research": res_all[:40],
    }
    out_path = os.path.join(DATA_DIR, "media_research.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    print(f"Saved {out_path} (youtube={len(payload['youtube'])}, research={len(payload['research'])})")


def build_history_30y():
    data = {
        "updatedAt": NOW,
        "events": EVENTS_30Y,
        "btcHalvings": BTC_HALVINGS,
        "indices": {},
        "assets": {},
        "btc": []
    }
    with ThreadPoolExecutor(max_workers=6) as ex:
        idx_futs = {k: ex.submit(fetch_monthly_closes, t, "1996-01-01") for k, t in INDICES_GLOBAL.items()}
        ast_futs = {k: ex.submit(fetch_monthly_closes, t, "2006-01-01") for k, t in ASSET_COMPARE.items()}
        btc_fut = ex.submit(fetch_monthly_closes, "BTC-USD", "2010-01-01")

        for k, f in idx_futs.items():
            data["indices"][k] = f.result()
        for k, f in ast_futs.items():
            data["assets"][k] = f.result()
        data["btc"] = btc_fut.result()

    out_path = os.path.join(DATA_DIR, "history_30y.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print(f"Saved {out_path}")


def build_liquidity():
    errors = {}
    walcl, m2, rrp, tga, hy, ff = [], [], [], [], [], []

    walcl, e1 = fetch_fred_csv("WALCL", timeout=6)
    if e1:
        errors["FRED"] = f"skipped after WALCL timeout/error: {e1}"
    else:
        with ThreadPoolExecutor(max_workers=5) as ex:
            f_m2 = ex.submit(fetch_fred_csv, "M2SL", 6)
            f_rrp = ex.submit(fetch_fred_csv, "RRPONTSYD", 6)
            f_tga = ex.submit(fetch_fred_csv, "WTREGEN", 6)
            f_hy = ex.submit(fetch_fred_csv, "BAMLH0A0HYM2", 6)
            f_ff = ex.submit(fetch_fred_csv, "FEDFUNDS", 6)
            m2, e2 = f_m2.result()
            rrp, e3 = f_rrp.result()
            tga, e4 = f_tga.result()
            hy, e5 = f_hy.result()
            ff, e6 = f_ff.result()
            for k, err in [("M2SL", e2), ("RRPONTSYD", e3), ("WTREGEN", e4), ("BAMLH0A0HYM2", e5), ("FEDFUNDS", e6)]:
                if err:
                    errors[k] = err

    with ThreadPoolExecutor(max_workers=5) as ex:
        f_tnx = ex.submit(fetch_monthly_closes, "^TNX", "2020-01-01")
        f_irx = ex.submit(fetch_monthly_closes, "^IRX", "2020-01-01")
        f_hyg = ex.submit(fetch_monthly_closes, "HYG", "2020-01-01")
        f_tlt = ex.submit(fetch_monthly_closes, "TLT", "2020-01-01")
        f_dxy = ex.submit(fetch_monthly_closes, "DX-Y.NYB", "2020-01-01")
        tnx, irx, hyg, tlt, dxy = f_tnx.result(), f_irx.result(), f_hyg.result(), f_tlt.result(), f_dxy.result()

    irx_map = {x["date"]: x["close"] for x in irx}
    yield_curve = [
        {"date": x["date"], "value": round(x["close"] - irx_map[x["date"]], 2)}
        for x in tnx if x["date"] in irx_map
    ]
    tlt_map = {x["date"]: x["close"] for x in tlt}
    hyg_tlt_ratio = [
        {"date": x["date"], "value": round(x["close"] / tlt_map[x["date"]], 3)}
        for x in hyg if x["date"] in tlt_map and tlt_map[x["date"]] > 0
    ]

    liq = {
        "updatedAt": NOW,
        "fedAssets_WALCL": walcl,
        "m2_M2SL": m2,
        "rrp_RRPONTSYD": rrp,
        "tga_WTREGEN": tga,
        "hyOas_BAMLH0A0HYM2": hy,
        "fedFunds_FEDFUNDS": ff,
        "backup_yieldCurve10Y3M": yield_curve,
        "backup_hygTltRatio": hyg_tlt_ratio,
        "backup_dxy": [{"date": x["date"], "value": x["close"]} for x in dxy],
        "errors": errors,
    }
    try:
        walcl_b = walcl[-1]["value"] / 1000.0
        tga_b = tga[-1]["value"] / 1000.0
        rrp_b = rrp[-1]["value"]
        liq["netLiquidityLatestBillion"] = round(walcl_b - tga_b - rrp_b, 1)
    except Exception:
        liq["netLiquidityLatestBillion"] = None

    out_path = os.path.join(DATA_DIR, "liquidity.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(liq, f, ensure_ascii=False, indent=2)
    print(f"Saved {out_path} (FRED errors: {len(errors)})")


def build_kr_direction_signal(q_map):
    """전날 미국증시(S&P500·나스닥·SOX·EWY·환율·금리·VIX) 기반 오늘 한국증시 방향성 신호등 산출"""
    sp = q_map.get("SP500")
    ndx = q_map.get("NASDAQ")
    sox = q_map.get("SOX")
    ewy = q_map.get("EWY")
    tnx = q_map.get("미국 10년물 국채")
    fx = q_map.get("원/달러 환율")
    vix = q_map.get("CBOE VIX")

    score = 0.0
    reasons = []

    if ewy:
        c = ewy["changePct"]
        score += max(-30, min(30, c * 18))
        reasons.append(f"MSCI 한국 ETF(EWY) {c:+.2f}% — 외국인 야간 한국물 심리 {'우호' if c >= 0.3 else ('부담' if c <= -0.3 else '중립')}")
    if sox:
        c = sox["changePct"]
        score += max(-28, min(28, c * 12))
        reasons.append(f"필라델피아 반도체(SOX) {c:+.2f}% — 삼성전자·SK하이닉스 시초가 {'긍정' if c >= 0.5 else ('압박' if c <= -0.5 else '보합')}")
    if ndx:
        c = ndx["changePct"]
        score += max(-20, min(20, c * 10))
    if sp:
        c = sp["changePct"]
        score += max(-15, min(15, c * 10))
    if fx:
        c = fx["changePct"]
        score += max(-12, min(12, -c * 14))
        if fx["price"] >= 1400 or c >= 0.5:
            reasons.append(f"원/달러 환율 {fx['price']:,.1f}원 ({c:+.2f}%) — 고환율/상승 시 외국인 수급 경계")
        elif c <= -0.3:
            reasons.append(f"원/달러 환율 {fx['price']:,.1f}원 ({c:+.2f}%) — 원화 강세, 외국인 순매수 우호")
    if tnx and (tnx["changePct"] >= 1.8 or tnx["price"] >= 4.8):
        score -= 10
        reasons.append(f"미국 10년물 국채 {tnx['price']:.2f}% ({tnx['changePct']:+.2f}%) — 고금리 할인율 압박")
    if vix and vix["changePct"] >= 6.0:
        score -= 8
        reasons.append(f"CBOE VIX {vix['price']:.2f} ({vix['changePct']:+.2f}%) — 야간 변동성 확대")

    score_int = int(round(max(-100, min(100, score))))
    if score_int >= 18:
        light, label, action = "GREEN", "🟢 강세 우호 (상승 출발 우세)", "반도체·주도 섹터 중심 눌림 분할 대응 가능, 시초가 추격은 자제"
    elif score_int <= -18:
        light, label, action = "RED", "🔴 약세 경계 (하락 출발·변동성 주의)", "오전 장 급락 추격 매수 금지, 현금 비중 유지 및 지지선 확인 우선"
    else:
        light, label, action = "YELLOW", "🟡 혼조 · 눈치보기 (종목 차별화)", "지수 베팅보다 실적·수주 우위 섹터(전력·조선·방산 등) 선별 대응"

    overnight_cards = []
    for lbl, key, pre, suf in [
        ("S&P 500", "SP500", "", ""),
        ("나스닥 종합", "NASDAQ", "", ""),
        ("필라델피아 반도체", "SOX", "", ""),
        ("MSCI 한국 (EWY)", "EWY", "$", ""),
        ("미 10년물 국채", "미국 10년물 국채", "", "%"),
        ("원/달러 환율", "원/달러 환율", "", "원"),
    ]:
        q = q_map.get(key)
        if q:
            overnight_cards.append({
                "label": lbl,
                "value": f"{pre}{q['price']:,.2f}{suf}",
                "changePct": q["changePct"],
                "date": q["date"],
            })

    return {
        "light": light,
        "score": score_int,
        "label": label,
        "action": action,
        "reasons": reasons[:4],
        "usOvernight": overnight_cards,
    }


def build_factor_flows(q_map):
    """주식·채권·금리·원자재·원유·금 6대 핵심 요인의 1D/1W/1M 흐름 판단 데이터"""
    specs = [
        ("주식 (S&P 500)", "SP500", "", "", "위험자산 대표 체력"),
        ("채권 (장기채 TLT)", "TLT", "$", "", "금리 하락·경기 둔화 방어"),
        ("금리 (미 10년물)", "미국 10년물 국채", "", "%", "상승 시 성장주 밸류 압박"),
        ("원자재 (PDBC)", "PDBC", "$", "", "인플레이션·실물 경기 바스켓"),
        ("원유 (WTI)", "WTI 원유", "$", "", "에너지 물가·지정학 바로미터"),
        ("금 (GLD)", "금 (GLD)", "$", "", "화폐가치 하락·위기 헤지"),
    ]
    items = []
    for lbl, key, pre, suf, role in specs:
        q = q_map.get(key)
        if not q:
            continue
        c1w, c1m = q["chg1w"], q["chg1m"]
        if c1w >= 1.2 and c1m >= 1.5:
            trend = "상승 추세"
        elif c1w <= -1.2 and c1m <= -1.5:
            trend = "하락 추세"
        elif c1w >= 1.0:
            trend = "단기 반등"
        elif c1w <= -1.0:
            trend = "단기 조정"
        else:
            trend = "횡보 관망"
        items.append({
            "label": lbl,
            "value": f"{pre}{q['price']:,.2f}{suf}",
            "chg1d": q["changePct"],
            "chg1w": c1w,
            "chg1m": c1m,
            "trend": trend,
            "role": role,
            "date": q["date"],
        })

    # 크로스-에셋 종합 흐름 진단
    sp_w = q_map["SP500"]["chg1w"] if q_map.get("SP500") else 0
    tlt_w = q_map["TLT"]["chg1w"] if q_map.get("TLT") else 0
    tnx_w = q_map["미국 10년물 국채"]["chg1w"] if q_map.get("미국 10년물 국채") else 0
    oil_w = q_map["WTI 원유"]["chg1w"] if q_map.get("WTI 원유") else 0
    gld_w = q_map["금 (GLD)"]["chg1w"] if q_map.get("금 (GLD)") else 0

    if sp_w >= 0.8 and tnx_w <= 0:
        regime_tag, verdict = "🟢 골디락스 / 위험자산 선호", "주식 상승 + 금리 안정 조합으로 성장주·지수 ETF에 가장 우호적인 흐름입니다."
    elif tnx_w >= 1.5 and oil_w >= 2.0:
        regime_tag, verdict = "🔴 인플레이션·고금리 압박", "금리와 원유가 동반 상승 중입니다. 고밸류 성장주 추격을 줄이고 현금·에너지·실물 방어 비중을 점검하세요."
    elif sp_w <= -1.0 and (tlt_w >= 0.8 or gld_w >= 0.8):
        regime_tag, verdict = "🟠 안전자산 선호 (Risk-Off)", "주식 약세 속 채권·금으로 자금이 이동 중입니다. 급락 추격 대신 방어 비중을 유지하세요."
    elif sp_w <= -1.0 and tlt_w <= -1.0:
        regime_tag, verdict = "🔴 유동성 긴축 (주식·채권 동반 약세)", "주식과 채권이 함께 흔들리는 고금리/유동성 압박 구간입니다. 단기채(SGOV)·현금이 최선의 방어선입니다."
    else:
        regime_tag, verdict = "🔵 순환매 · 혼조 균형", "뚜렷한 한 방향 쏠림보다 자산·섹터별 차별화 장세입니다. 주도 업종과 실적 우량주 위주로 압축하세요."

    return {
        "regimeTag": regime_tag,
        "verdict": verdict,
        "items": items,
    }


def update_daily_macro():
    out_path = os.path.join(DATA_DIR, "daily_v3.json")
    macro_specs = [
        ("미국 10년물 국채", ["^TNX"], "", "%"),
        ("CBOE VIX", ["^VIX"], "", ""),
        ("달러 인덱스 (DXY)", ["DX-Y.NYB", "UUP"], "", ""),
        ("금 (GLD)", ["GLD", "GC=F"], "$", ""),
        ("WTI 원유", ["CL=F", "BZ=F", "USO"], "$", ""),
        ("구리 선물", ["HG=F", "CPER"], "$", ""),
        ("KOSPI", ["^KS11"], "", ""),
        ("원/달러 환율", ["KRW=X"], "", "원"),
    ]
    extra_specs = [
        ("SP500", ["^GSPC"]),
        ("KOSDAQ", ["^KQ11"]),
        ("DOW", ["^DJI"]),
        ("NIKKEI225", ["^N225"]),
        ("TAIEX", ["^TWII"]),
        ("SHANGHAI", ["000001.SS"]),
        ("HSI", ["^HSI"]),
        ("NSEI", ["^NSEI"]),
        ("EUROSTOXX50", ["^STOXX50E"]),
        ("DAX", ["^GDAXI"]),
        ("FTSE", ["^FTSE"]),
        ("NASDAQ", ["^IXIC"]),
        ("SOX", ["^SOX", "SOXX"]),
        ("EWY", ["EWY"]),
        ("TLT", ["TLT"]),
        ("PDBC", ["PDBC", "DBC"]),
        ("GC", ["GC=F", "GLD"]),
    ]

    with ThreadPoolExecutor(max_workers=8) as ex:
        futs = {lbl: ex.submit(fetch_quote_with_trends, tks) for lbl, tks, _, _ in macro_specs}
        ext_futs = {k: ex.submit(fetch_quote_with_trends, tks) for k, tks in extra_specs}
        news_fut = ex.submit(build_top3_news)

        quotes = {lbl: f.result() for lbl, f in futs.items()}
        for k, f in ext_futs.items():
            quotes[k] = f.result()
        top3_news = news_fut.result()

    try:
        with open(out_path, "r", encoding="utf-8") as f:
            prev_daily = json.load(f)
    except FileNotFoundError:
        prev_daily = {}

    macro_list = []
    for lbl, tks, pre, suf in macro_specs:
        q = quotes.get(lbl)
        if q:
            used_note = "" if q["ticker"] == tks[0] else f" · {q['ticker']} 대체"
            macro_list.append({
                "label": lbl,
                "value": f"{pre}{q['price']:,.2f}{suf}",
                "rawValue": round(q["price"], 4),
                "changePct": q["changePct"],
                "chg1w": q["chg1w"],
                "chg1m": q["chg1m"],
                "ticker": q["ticker"],
                "sub": f"자동 갱신 ({q['date']}{used_note})"
            })
        else:
            macro_list.append({
                "label": lbl,
                "value": "-",
                "rawValue": None,
                "changePct": None,
                "ticker": tks[0],
                "sub": "일시 미수신"
            })

    ratios = {}
    hg_q = quotes.get("구리 선물")
    gc_q = quotes.get("GC")
    if hg_q and gc_q and gc_q["price"] > 0:
        ratios["copperGoldRatio"] = round(hg_q["price"] / gc_q["price"], 5)
    fx_q = quotes.get("원/달러 환율")
    if fx_q:
        ratios["krwUsd"] = round(fx_q["price"], 1)

    kr_direction = build_kr_direction_signal(quotes)
    factor_flows = build_factor_flows(quotes)

    ticker_to_q = {
        "^KS11": quotes.get("KOSPI"),
        "^KQ11": quotes.get("KOSDAQ"),
        "^GSPC": quotes.get("SP500"),
        "^IXIC": quotes.get("NASDAQ"),
        "^DJI": quotes.get("DOW"),
        "^SOX": quotes.get("SOX"),
        "^N225": quotes.get("NIKKEI225"),
        "^TWII": quotes.get("TAIEX"),
        "000001.SS": quotes.get("SHANGHAI"),
        "^HSI": quotes.get("HSI"),
        "^NSEI": quotes.get("NSEI"),
        "^STOXX50E": quotes.get("EUROSTOXX50"),
        "^GDAXI": quotes.get("DAX"),
        "^FTSE": quotes.get("FTSE"),
    }
    global_markets = []
    for region, flag, name, tk, nv_url in GLOBAL_MARKET_SPECS:
        q = ticker_to_q.get(tk)
        global_markets.append({
            "region": region,
            "flag": flag,
            "name": name,
            "ticker": tk,
            "price": round(q["price"], 2) if q else None,
            "chg1d": q["changePct"] if q else 0.0,
            "chg1w": q["chg1w"] if q else 0.0,
            "chg1m": q["chg1m"] if q else 0.0,
            "date": q["date"] if q else "",
            "yahooUrl": f"https://finance.yahoo.com/quote/{urllib.parse.quote(tk)}",
            "naverUrl": nv_url,
        })

    daily = {
        "version": "3.8.0",
        "updatedAt": NOW,
        "macro": macro_list,
        "extraRatios": ratios,
        "krDirection": kr_direction,
        "top3News": top3_news,
        "factorFlows": factor_flows,
        "globalMarkets": global_markets,
        "calendarEvents": prev_daily.get("calendarEvents", [])
    }

    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(daily, f, ensure_ascii=False, indent=2)
    print(f"Updated {out_path} (krDirection={kr_direction['light']}, top3News={len(top3_news)}, factorFlows={len(factor_flows['items'])})")



# ============================================================
# 8. 부동산 전용 자동 수집 (부읽남TV 등 유튜브 RSS + 서울/전국/교통/정책 뉴스)
# ============================================================
REAL_ESTATE_YT_CHANNELS = [
    {"name": "부읽남TV", "channel_id": "UC2QeHNJFfuQWB4cy3M-745g", "handle": "@buiknam_tv"},
    {"name": "월급쟁이부자들TV", "channel_id": "", "handle": "@weolbu_official"},
    {"name": "집코노미TV", "channel_id": "", "handle": "@jipconomy"},
    {"name": "빠숑의세상답사기", "channel_id": "", "handle": "@smarttube"},
]

REAL_ESTATE_NEWS_QUERIES = [
    ("서울·수도권 시황", "서울 아파트 매매 전세 실거래가 강남 마용성 노도강"),
    ("전국·지방 시황", "전국 아파트 집값 부산 대구 대전 세종 입주물량 미분양"),
    ("교통망·개발계획", "GTX 개통 재건축 재개발 1기신도시 용산 개발계획"),
    ("정책·대출·세금", "부동산 대책 주담대 금리 DSR 양도세 종부세 청약"),
]


def resolve_yt_channel_id(handle):
    """@handle 페이지에서 channelId(UC...) 자동 추출 (API 키 불필요)"""
    if not handle:
        return ""
    h = handle if handle.startswith("@") else "@" + handle
    url = f"https://www.youtube.com/{h}"
    try:
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                "Accept-Language": "ko-KR,ko;q=0.9",
            },
        )
        with urllib.request.urlopen(req, timeout=8) as resp:
            html_txt = resp.read().decode("utf-8", errors="ignore")
        for pat in [r'"externalId":"(UC[a-zA-Z0-9_-]{22})"', r'"channelId":"(UC[a-zA-Z0-9_-]{22})"', r'channel/(UC[a-zA-Z0-9_-]{22})']:
            m = re.search(pat, html_txt)
            if m:
                return m.group(1)
    except Exception as e:
        print(f"[WARN] resolve_yt_channel_id {h} failed: {e}")
    return ""


def fetch_re_youtube(ch):
    cid = ch.get("channel_id") or resolve_yt_channel_id(ch.get("handle", ""))
    if not cid:
        return []
    url = f"https://www.youtube.com/feeds/videos.xml?channel_id={cid}"
    items = []
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            xml_bytes = resp.read()
        root = ET.fromstring(xml_bytes)
        ns = {"atom": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015"}
        for entry in root.findall("atom:entry", ns)[:8]:
            title = entry.findtext("atom:title", default="", namespaces=ns).strip()
            link_el = entry.find("atom:link", ns)
            link = link_el.attrib.get("href", "") if link_el is not None else ""
            pub = entry.findtext("atom:published", default="", namespaces=ns)[:10]
            if title and link:
                items.append({
                    "channel": ch["name"],
                    "title": title,
                    "url": link,
                    "date": pub,
                })
    except Exception as e:
        print(f"[WARN] RE YouTube RSS {ch['name']} failed: {e}")
    return items


def build_real_estate():
    yt_list = []
    news_list = []
    with ThreadPoolExecutor(max_workers=6) as ex:
        yt_futs = [ex.submit(fetch_re_youtube, ch) for ch in REAL_ESTATE_YT_CHANNELS]
        news_futs = [ex.submit(fetch_google_news_rss, cat, q, 6) for cat, q in REAL_ESTATE_NEWS_QUERIES]
        for f in yt_futs:
            yt_list.extend(f.result())
        for f in news_futs:
            news_list.extend(f.result())

    yt_list.sort(key=lambda x: x.get("date", ""), reverse=True)
    payload = {
        "updatedAt": NOW,
        "youtube": yt_list[:28],
        "news": news_list[:24],
    }
    out_path = os.path.join(DATA_DIR, "real_estate.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    print(f"Saved {out_path} (re_youtube={len(payload['youtube'])}, re_news={len(payload['news'])})")


if __name__ == "__main__":
    update_daily_macro()
    build_history_30y()
    build_liquidity()
    build_media_research()
    build_real_estate()
