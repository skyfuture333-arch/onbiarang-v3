import os
import json
import urllib.request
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
    "KODEX200": "069500.KS",
    "SP500": "^GSPC",
    "NASDAQ": "^IXIC",
    "DOW": "^DJI",
    "NIKKEI225": "^N225",
    "TAIEX": "^TWII",
    "SHANGHAI": "000001.SS",
}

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


def fetch_latest_close(ticker):
    try:
        hist = yf.Ticker(ticker).history(period="5d")
        if hist is not None and not hist.empty:
            return float(hist["Close"].iloc[-1])
    except Exception as e:
        print(f"[WARN] latest {ticker} failed: {e}")
    return None


def fetch_fred_csv(series_id, timeout=6):
    """FRED 공개 CSV 조회 (빠른 타임아웃 6초 — 지연 시 즉시 탈출)"""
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

    # Fail-Fast: 첫 번째 FRED 요청(WALCL)이 6초 내 응답 없으면 나머지 5개 즉시 스킵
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

    # yfinance 기반 유동성/금리/신용 시계열 (병렬 고속 수집)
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


def update_daily_macro():
    out_path = os.path.join(DATA_DIR, "daily_v3.json")
    try:
        with open(out_path, "r", encoding="utf-8") as f:
            daily = json.load(f)
    except FileNotFoundError:
        daily = {
            "version": "3.2.2",
            "macro": [
                {"label": "미국 10년물 국채", "value": "-", "sub": "자동 갱신"},
                {"label": "CBOE VIX", "value": "-", "sub": "자동 갱신"},
                {"label": "달러 인덱스 (DXY)", "value": "-", "sub": "자동 갱신"},
                {"label": "금 (GLD)", "value": "-", "sub": "자동 갱신"},
                {"label": "WTI 원유", "value": "-", "sub": "자동 갱신"},
                {"label": "구리 선물", "value": "-", "sub": "자동 갱신"},
                {"label": "KOSPI", "value": "-", "sub": "자동 갱신"},
                {"label": "원/달러 환율", "value": "-", "sub": "자동 갱신"},
            ],
            "calendarEvents": []
        }

    daily["updatedAt"] = NOW
    ticker_map = {
        "미국 10년물 국채": ("^TNX", "", "%"),
        "CBOE VIX": ("^VIX", "", ""),
        "달러 인덱스 (DXY)": ("DX-Y.NYB", "", ""),
        "금 (GLD)": ("GLD", "$", ""),
        "WTI 원유": ("CL=F", "$", ""),
        "구리 선물": ("HG=F", "$", ""),
        "KOSPI": ("^KS11", "", ""),
        "원/달러 환율": ("KRW=X", "", "원"),
    }

    unique_tickers = list({v[0] for v in ticker_map.values()} | {"GC=F"})
    with ThreadPoolExecutor(max_workers=6) as ex:
        res_map = {tk: ex.submit(fetch_latest_close, tk) for tk in unique_tickers}
        latest = {tk: f.result() for tk, f in res_map.items()}

    for m in daily.get("macro", []):
        lbl = m.get("label", "")
        if lbl in ticker_map:
            tk, pre, suf = ticker_map[lbl]
            val = latest.get(tk)
            if val is not None:
                m["value"] = f"{pre}{val:,.2f}{suf}"
                m["sub"] = f"자동 갱신 ({NOW[:10]})"

    ratios = {}
    hg = latest.get("HG=F")
    gc = latest.get("GC=F")
    if hg and gc:
        ratios["copperGoldRatio"] = round(hg / gc, 5)
    fx = latest.get("KRW=X")
    if fx:
        ratios["krwUsd"] = round(fx, 1)
    daily["extraRatios"] = ratios

    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(daily, f, ensure_ascii=False, indent=2)
    print(f"Updated {out_path}")


if __name__ == "__main__":
    update_daily_macro()
    build_history_30y()
    build_liquidity()
