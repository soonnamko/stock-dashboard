#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""13대 검색식 실시간 포착 — GitHub Actions 용 독립 스캔 스크립트 (피클 크레딧 0).

하는 일
  1) 네이버 실시간 시세(polling) + state/bars_base.json.gz(과거 일봉) + state/bars_delta.json(기준일 이후 일봉)으로
     순남 님의 13대 조건검색식을 평일 장중에 계산합니다.
  2) 결과를 docs/data.json 에 쓰고, 새로 포착된 종목의 차트 PNG를 docs/charts/ 에 만듭니다.
  3) 새 포착 종목은 '네이버 뉴스 제목 + 단순 키워드' 1차 필터로 재료/위험 키워드를 분류합니다.
     (AI 가 공시·뉴스 원문을 읽는 정밀 검증을 대신하지 못하는 보조 필터입니다.)
  4) 환경변수 TELEGRAM_BOT_TOKEN · TELEGRAM_CHAT_ID 가 둘 다 있을 때만 새 포착을 텔레그램(HTML)으로 보냅니다.
     토큰은 코드에 절대 적지 않고 GitHub Secrets 로만 받습니다.

사용 예
    python3 scripts/scan.py                # 평일 장중 정상 스캔 (09:05~16:00 KST, 14:00~15:20 휴지)
    python3 scripts/scan.py --force        # 장 시간대 밖이어도 장이 열려 있으면 실행 (수동 실행용)
    python3 scripts/scan.py --limit 200    # 테스트용: 앞의 200종목만 계산
    python3 scripts/scan.py --no-charts    # 차트 이미지 생성 생략
    python3 scripts/scan.py --no-telegram  # 텔레그램 발송 생략
"""
import argparse
import gzip
import html
import json
import os
import re
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

# ------------------------------------------------------------------ paths
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(SCRIPT_DIR)
STATE = os.path.join(ROOT, "state")
DOCS = os.path.join(ROOT, "docs")
CHARTS = os.path.join(DOCS, "charts")

BASE = os.path.join(STATE, "bars_base.json.gz")
DELTA = os.path.join(STATE, "bars_delta.json")
WATCH = os.path.join(STATE, "watch.json")
HISTORY = os.path.join(STATE, "history.json")
AVOID = os.path.join(STATE, "avoid.json")
NAMES_EXTRA = os.path.join(STATE, "names_extra.json")
MATERIALS = os.path.join(STATE, "materials.json")
SECTORS = os.path.join(STATE, "sectors.json")
TOP60 = os.path.join(STATE, "top60.json")
NEWS = os.path.join(STATE, "news.json")
MARKET = os.path.join(STATE, "market.json")
QUOTES = os.path.join(STATE, "quotes.json")
CAUGHT = os.path.join(STATE, "caught.json")
EXTRA_SIGNALS = os.path.join(STATE, "extra_signals.json")
DATA_JSON = os.path.join(DOCS, "data.json")

KST = timezone(timedelta(hours=9))

H = {"User-Agent": "Mozilla/5.0", "Referer": "https://m.stock.naver.com/"}
H_PC = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36",
    "Referer": "https://finance.naver.com/",
}
H_MOB = {
    "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15",
    "Referer": "https://m.stock.naver.com/",
}

# 13대 검색식: (watch.json 저장 키, 화면·차트 키, 화면 제목 원명)
SIGNAL_DEFS = [
    ("sent_cm", "cm", "cm슬랭 구름위"),
    ("sent_bowl", "bowl", "밥그릇 3번자리"),
    ("sent_riemann", "riemann", "리만슈트맥스 먼저나옴"),
    ("sent_pro", "pro", "PRO 이격도"),
    ("sent_super_blue", "super_blue", "1- 슈퍼 파란신호"),
    ("sent_super_conv", "super_conv", "2- 슈퍼 수렴신호"),
    ("sent_super_base", "super_base", "슈퍼트렌드바닥돌파"),
    ("sent_larry", "larry", "래리윌리암스 월시초가 기준선"),
    ("sent_new_month", "new_month", "new월시초돌파"),
    ("sent_turtle", "turtle", "터틀신호"),
    ("sent_ichimoku4", "ichimoku4", "일목 4선 상승·선행2 돌파"),
    ("sent_ichimoku_yang", "ichimoku_yang", "일목 양운전환"),
    ("sent_riemann_sig1", "riemann_sig1", "리만 신호1_바닥변곡"),
]
SENT_KEYS = [d[0] for d in SIGNAL_DEFS]
LABELS = {d[1]: d[2] for d in SIGNAL_DEFS}

CAPS = {
    "cm": 3, "bowl": 2, "riemann": 3, "pro": 3, "super_blue": 2, "super_conv": 2,
    "super_base": 3, "larry": 3, "new_month": 3, "turtle": 3, "ichimoku4": 3,
    "ichimoku_yang": 3, "riemann_sig1": 3,
}
RECENT_DAYS = 14
AVOID_DAYS = 14
ROLLOVER_DAYS = 20          # bars_delta 에 쌓인 거래일이 이만큼 넘으면 bars_base 로 합쳐 기준일을 갱신
DEFAULT_WATCHLIST = ["329180", "034020", "083650", "298040", "006360", "009150"]

# 단순 키워드 1차 필터 (뉴스 제목 기준)
RISK_KW = [
    "유상증자", "전환사채", "신주인수권", "감자", "관리종목", "투자경고", "투자위험",
    "불성실공시", "상장폐지", "횡령", "배임", "영업손실", "순손실", "적자", "주식담보",
    "담보제공", "담보 제공", "최대주주 변경", "최대주주변경", "무자본", "유동성",
]
RISK_RE = re.compile(r"(?<![A-Za-z])(CB|BW)(?![A-Za-z])")
POS_KW = [
    "수주", "계약", "공급", "납품", "투자", "증설", "증액", "인증", "허가", "승인",
    "FDA", "특허", "실적", "흑자", "턴어라운드", "MOU", "협약", "인수", "합병", "발주",
    "개발", "출시", "가격 인상", "수혜", "확대", "최대", "신고가", "상향",
]
CONFIRMED_KW = ["수주", "계약", "공급", "납품", "투자", "증설", "증액", "인증", "허가", "승인", "발주", "공시"]


# ------------------------------------------------------------------ small helpers
def read_json(path, default=None):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save_atomic(path, obj, compact=True):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        if compact:
            json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))
        else:
            json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def read_gz_json(path, default=None):
    try:
        with gzip.open(path, "rb") as f:
            return json.loads(f.read().decode("utf-8"))
    except Exception:
        return default


def norm_date(s):
    return str(s or "").replace("-", "")[:8]


def parse_krw(s):
    if not s or not isinstance(s, str):
        return None
    s = s.replace(",", "").strip()
    jo = re.search(r"([0-9.]+)\s*조", s)
    eok = re.search(r"([0-9.]+)\s*억", s)
    man = re.search(r"([0-9.]+)\s*만", s)
    total = 0.0
    got = False
    for m, mul in ((jo, 1e12), (eok, 1e8), (man, 1e4)):
        if m:
            total += float(m.group(1)) * mul
            got = True
    if not got:
        try:
            total = float(s)
        except Exception:
            return None
    return total


def ema_series(v, n):
    a = 2.0 / (n + 1.0)
    out = []
    e = v[0]
    for x in v:
        e = e + a * (x - e)
        out.append(e)
    return out


def ema_mean_seed(vals, n):
    """bars_base 의 EMA 스냅샷과 같은 계산: seed = 첫 n봉 평균."""
    out = [None] * len(vals)
    if len(vals) < n:
        return out
    a = 2.0 / (n + 1.0)
    e = sum(vals[:n]) / n
    out[n - 1] = e
    for i in range(n, len(vals)):
        e = vals[i] * a + e * (1 - a)
        out[i] = e
    return out


def fetch_daily(code, count=40):
    url = "https://fchart.stock.naver.com/sise.nhn?symbol=%s&timeframe=day&count=%d&requestType=0" % (code, count)
    try:
        req = urllib.request.Request(url, headers=H_PC)
        with urllib.request.urlopen(req, timeout=12) as r:
            txt = r.read().decode("euc-kr", "ignore")
        rows = []
        for m in txt.split('<item data="')[1:]:
            f = m.split('"')[0].split("|")
            if len(f) < 6:
                continue
            try:
                rows.append([f[0]] + [round(float(x), 4) for x in f[1:6]])
            except ValueError:
                continue
        rows.sort(key=lambda r: r[0])
        return rows
    except Exception:
        return []


def get_json(url, headers=H, timeout=12):
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "ignore"))


# ------------------------------------------------------------------ news keyword first-pass filter
def fetch_news(code, page_size=8):
    """네이버 종목 뉴스 최신 제목 목록 [{t, u, d}]."""
    out = []
    try:
        url = "https://m.stock.naver.com/api/news/stock/%s?pageSize=%d&page=1" % (code, page_size)
        js = get_json(url, H_MOB, timeout=6)
        groups = js if isinstance(js, list) else [js]
        for g in groups:
            items = (g or {}).get("items") or []
            for it in items:
                t = html.unescape(str(it.get("title") or it.get("titleFull") or "")).strip()
                u = it.get("mobileNewsUrl") or ""
                dt = str(it.get("datetime") or "")
                if t:
                    out.append({"t": t, "u": u, "d": dt})
                if len(out) >= page_size:
                    break
            if len(out) >= page_size:
                break
    except Exception:
        pass
    return out


def classify_titles(titles):
    neg, pos_hits = [], []
    mat_title = ""
    for t in titles:
        if RISK_RE.search(t) or any(k in t for k in RISK_KW):
            kw = next((k for k in RISK_KW if k in t), None) or (RISK_RE.search(t).group(1) if RISK_RE.search(t) else "")
            if kw and kw not in neg:
                neg.append(kw)
        elif any(k in t for k in POS_KW) and not mat_title:
            pos_hits.append(t)
            mat_title = t
    mat_type = ""
    if mat_title:
        mat_type = "confirmed" if any(k in mat_title for k in CONFIRMED_KW) else "expected"
    return {"neg": neg, "pos": bool(mat_title), "mat_title": mat_title, "mat_type": mat_type}


def enrich_news(cands):
    """새 포착 후보들의 종목 뉴스 제목으로 단순 키워드 1차 필터를 돌린다."""
    out = {}
    uniq = []
    for r in cands:
        c = r.get("code")
        if c and c not in out:
            out[c] = None
            uniq.append(c)

    def job(code):
        return code, fetch_news(code)

    if uniq:
        with ThreadPoolExecutor(max_workers=8) as ex:
            for code, titles in ex.map(job, uniq):
                cls = classify_titles([t["t"] for t in titles])
                cls["news"] = titles[:3]
                out[code] = cls
    return out


# ------------------------------------------------------------------ telegram
def send_telegram_html(text):
    token = os.environ.get("TELEGRAM_BOT_TOKEN") or ""
    chat = os.environ.get("TELEGRAM_CHAT_ID") or ""
    if not token or not chat:
        return False, "TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID Secrets 미설정 — 발송 생략"
    # 4,096자 제한 → 3,900자 단위로 분할
    chunks, cur = [], ""
    for line in text.split("\n"):
        if len(cur) + len(line) + 1 > 3900:
            chunks.append(cur)
            cur = line
        else:
            cur = (cur + "\n" + line) if cur else line
    if cur:
        chunks.append(cur)
    ok_all = True
    last_err = ""
    for ch in chunks:
        payload = json.dumps({
            "chat_id": chat, "text": ch, "parse_mode": "HTML", "disable_web_page_preview": True,
        }).encode("utf-8")
        req = urllib.request.Request(
            "https://api.telegram.org/bot%s/sendMessage" % token,
            data=payload, headers={"Content-Type": "application/json"}, method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                r.read()
        except Exception as e:
            ok_all = False
            last_err = str(e)
    return ok_all, last_err


def _fmt_ratio(r):
    try:
        v = float(r)
    except Exception:
        return "-"
    return ("+%.2f%%" if v > 0 else "%.2f%%") % v


def build_telegram_html(sent_items, sectors, names):
    """action.md 형식에 맞춘 간결한 HTML 메시지."""
    by_kind = {}
    for r in sent_items:
        by_kind.setdefault(r["kind"], []).append(r)
    lines = []
    for key, kind, label in SIGNAL_DEFS:
        items = by_kind.get(kind) or []
        if not items:
            continue
        lines.append("<b>%s</b> (실시간 포착)" % label)
        lines.append("")
        for i, r in enumerate(items, 1):
            code = r["code"]
            nm = html.escape(str(r.get("name") or names.get(code) or code), quote=False)
            url = "https://finance.naver.com/item/main.naver?code=%s" % code
            price = r.get("price") or 0
            price_txt = ("%s원" % format(int(price), ",")) if price else "-"
            ratio_txt = _fmt_ratio(r.get("ratio"))
            sec = sectors.get(code) or ""
            sec_txt = (" · (%s)" % html.escape(sec, quote=False)) if sec else ""
            lines.append('%d. 🟢 <b><a href="%s">%s(%s)</a></b> <b>%s (%s)</b>%s' % (
                i, url, nm, code, price_txt, ratio_txt, sec_txt))
            if r.get("mat"):
                tag = "재료있음(확정)" if r.get("mat_type") == "confirmed" else "재료있음(기대)"
                lines.append("• %s — %s" % (tag, html.escape(str(r["mat"])[:140], quote=False)))
            elif r.get("risk"):
                lines.append("• 키워드 주의 — %s" % html.escape(str(r["risk"])[:120], quote=False))
            else:
                lines.append("• 특이 재료 없음 (뉴스 제목 키워드 기준 · 직접 확인)")
            links = []
            nw = r.get("news") or []
            if nw and nw[0].get("u"):
                links.append('<a href="%s">뉴스</a>' % html.escape(nw[0]["u"]))
            links.append('<a href="https://dart.fss.or.kr/dsab007/main.do?option=corp&amp;textCrpNm=%s">DART 공시</a>'
                         % urllib.parse.quote(str(r.get("name") or "")))
            lines.append("• " + " · ".join(links))
        lines.append("")
    return "\n".join(lines).strip()


# ------------------------------------------------------------------ chart rendering
def optimize_png(src, dst):
    try:
        from PIL import Image
        im = Image.open(src).convert("RGB")
        im.thumbnail((1100, 680))
        im = im.quantize(colors=128)
        im.save(dst, format="PNG", optimize=True)
        if os.path.getsize(dst) > 175000:
            im = im.quantize(colors=64)
            im.save(dst, format="PNG", optimize=True)
        return True
    except Exception:
        try:
            import shutil
            shutil.copyfile(src, dst)
            return True
        except Exception:
            return False


def generate_charts(items, today_str, max_charts=12):
    """새로 포착된 종목 위주로 차트 PNG 생성 (최근 것만 남기고 오래된 파일은 정리)."""
    render = os.path.join(SCRIPT_DIR, "render_chart.py")
    if not os.path.exists(render):
        return
    os.makedirs(CHARTS, exist_ok=True)
    # 종류별로 골고루 섞고, 거래대금(score) 순
    by_kind = {}
    for r in sorted(items, key=lambda x: -(x.get("score") or 0)):
        by_kind.setdefault(r["kind"], []).append(r)
    picked, used = [], set()
    idx = 0
    while len(picked) < max_charts:
        added = False
        for k, lst in by_kind.items():
            if idx < len(lst):
                r = lst[idx]
                key = (r["code"], r["kind"])
                if key not in used:
                    used.add(key)
                    picked.append(r)
                    added = True
                if len(picked) >= max_charts:
                    break
        if not added:
            break
        idx += 1

    made = 0
    for r in picked:
        out = os.path.join(CHARTS, "%s_%s_%s.png" % (today_str, r["code"], r["kind"]))
        if os.path.exists(out):
            continue
        tmp_raw = out + ".raw.png"
        try:
            subprocess.run(
                [sys.executable, render, "--code", r["code"], "--signal", r["kind"],
                 "--out", tmp_raw, "--state-dir", STATE],
                timeout=60, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            if optimize_png(tmp_raw, out):
                made += 1
        except Exception as e:
            print("차트 생성 실패 %s %s: %s" % (r["code"], r["kind"], e), file=sys.stderr)
        finally:
            try:
                if os.path.exists(tmp_raw):
                    os.remove(tmp_raw)
            except Exception:
                pass
    # 오래된 차트 정리: 파일명 날짜가 3일 넘은 것 삭제 (용량 절약)
    cutoff = (datetime.now(KST) - timedelta(days=3)).strftime("%Y%m%d")
    try:
        for fn in os.listdir(CHARTS):
            m = re.match(r"^(\d{8})_", fn)
            if m and m.group(1) < cutoff:
                os.remove(os.path.join(CHARTS, fn))
    except Exception:
        pass
    print("차트 %d개 생성" % made)


# ------------------------------------------------------------------ dashboard payload (docs/data.json)
MAT_CONFIRMED_KW = ("수주", "계약", "공시", "투자", "인증", "증액", "EPC", "발주")


def _mat_flag(txt):
    return 1 if any(k in txt for k in MAT_CONFIRMED_KW) else 0


def _active_avoid(items, now):
    cutoff = (now - timedelta(days=AVOID_DAYS)).strftime("%Y%m%d")
    out = {}
    for c, v in (items or {}).items():
        if isinstance(v, dict) and norm_date(v.get("d")) >= cutoff:
            out[c] = v
    return out


def build_payload(now=None):
    """state/ 파일들로 docs/data.json 페이로드를 만든다 (정적 GitHub Pages 용)."""
    now = now or datetime.now(KST)
    base = read_gz_json(BASE, {"codes": {}}) or {"codes": {}}
    codes = base.get("codes") or {}
    names = {c: (v.get("n") or c) for c, v in codes.items()}
    nx = read_json(NAMES_EXTRA, {}) or {}
    if isinstance(nx, dict):
        for c, n in nx.items():
            if c and n:
                names[c] = n
    quotes_all = read_json(QUOTES, {}) or {}
    if isinstance(quotes_all, dict):
        for c, q in quotes_all.items():
            if isinstance(q, dict) and q.get("name"):
                names[c] = q["name"]

    watch = read_json(WATCH, {}) or {}
    history = read_json(HISTORY, {}) or {}
    caught = read_json(CAUGHT, {}) or {}
    if not isinstance(caught, dict):
        caught = {}
    caught_dates = caught.get("dates") if isinstance(caught.get("dates"), dict) else caught
    avoid_items = _active_avoid((read_json(AVOID, {}) or {}).get("items"), now)
    sector_map = read_json(SECTORS, {}) or {}
    materials = read_json(MATERIALS, {}) or {}
    news_list = read_json(NEWS, []) or []
    top60 = read_json(TOP60, []) or []
    extra_signals = read_json(EXTRA_SIGNALS, []) or []

    watch_date = watch.get("date") or now.strftime("%Y-%m-%d")
    today_str = now.strftime("%Y%m%d")

    labels = dict(LABELS)
    signals = []
    seen = set()

    def push(day, sig, code, det=None):
        key = (day, sig, code)
        if not day or not sig or not code or key in seen:
            return
        seen.add(key)
        row = {"d": day, "c": code, "s": sig}
        det = det or {}
        if det.get("p") not in (None, 0, 0.0):
            row["p"] = det["p"]
        if det.get("r") not in (None, 0, 0.0):
            row["r"] = det["r"]
        if det.get("n"):
            row["n"] = str(det["n"])[:200]
        if det.get("l") is not None:
            row["l"] = det["l"]
        signals.append(row)

    # 1) 과거 시드(12/16~12/18 등 기존 대시보드에만 있던 기록)
    for r in extra_signals:
        if isinstance(r, dict) and r.get("c") and r.get("s") and r.get("d"):
            push(r["d"], r["s"], r["c"], r)

    # 2) watch / history 의 sent_* 코드 + caught 상세
    def detail_for(day, sig, code):
        for it in (caught_dates.get(day) or []):
            if it.get("c") == code and it.get("s") == sig:
                return it
        if day == watch_date and isinstance(quotes_all.get(code), dict):
            q = quotes_all[code]
            return {"p": q.get("price"), "r": q.get("rate")}
        return None

    def add_day(day, wobj):
        if not isinstance(wobj, dict):
            return
        for key, sig, _label in SIGNAL_DEFS:
            for c in reversed(wobj.get(key) or []):
                if c in avoid_items:      # 결격·보류로 걸러진 종목은 기존 대시보드처럼 숨김
                    continue
                push(day, sig, c, detail_for(day, sig, c))

    add_day(watch_date, watch)
    if isinstance(history, dict):
        for d in sorted(history.keys(), reverse=True):
            add_day(d, history[d])

    dates = sorted({s["d"] for s in signals if s.get("d")}, reverse=True)

    # 종목명·업종·재료
    mats = {}
    for c, txt in materials.items():
        if isinstance(txt, str) and txt:
            mats[c] = [_mat_flag(txt), txt if len(txt) <= 80 else txt[:79] + "…"]
    for nitem in news_list:
        c = nitem.get("code")
        if c and str(nitem.get("tag", "")).startswith("호재") and c not in mats:
            t = nitem.get("title", "")
            if t:
                mats[c] = [_mat_flag(t), t if len(t) <= 80 else t[:79] + "…"]

    # top60 (12-19 순위표 시드)
    top60_slim = []
    for i, item in enumerate(top60, 1):
        if not isinstance(item, dict):
            continue
        c = item.get("code", "")
        if not c:
            continue
        row = {
            "rank": i, "code": c, "name": item.get("name") or names.get(c, c),
            "grade": item.get("grade", "🟡"), "score": item.get("score", 0),
            "close": int(item.get("close", 0) or 0), "d1": item.get("d1", 0),
            "wk": item.get("wk", 0), "supply": item.get("supply", 0),
            "chart": item.get("chart", 0), "mat": item.get("mat", 0),
            "per": item.get("per", "-"), "pbr": item.get("pbr", "-"),
            "sector": sector_map.get(c, ""),
        }
        rw = item.get("risk_why", "")
        if rw:
            row["risk_why"] = rw
        top60_slim.append(row)

    # 업종 (신호·top60·관심종목·검색에서 쓰는 코드만)
    used_codes = set(s["c"] for s in signals) | set(t["code"] for t in top60_slim) | set(DEFAULT_WATCHLIST)
    used_codes |= set(quotes_all.keys())
    sectors = {c: sector_map[c] for c in used_codes if c in sector_map}

    # 차트 맵: docs/charts/*.png → { "코드|신호": "charts/파일명" }
    charts = {}
    try:
        for fn in os.listdir(CHARTS):
            m = re.match(r"^(\d{8})_([0-9A-Z]{6})_([a-z0-9_]+)\.png$", fn)
            if not m:
                continue
            key = m.group(2) + "|" + m.group(3)
            if key not in charts or m.group(1) > charts[key][0]:
                charts[key] = (m.group(1), fn)
    except Exception:
        pass
    charts = {k: "charts/" + v[1] for k, v in charts.items()}

    market = read_json(MARKET, {}) or {}
    observed_at = watch.get("observed_at") or now.isoformat(timespec="seconds")

    payload = {
        "updated_at": observed_at,
        "watch_date": watch_date,
        "dates": dates,
        "holdings": [],
        "labels": labels,
        "names": names,
        "sectors": sectors,
        "mats": mats,
        "signals": signals,
        "top60": top60_slim,
        "news": news_list,
        "default_watchlist": DEFAULT_WATCHLIST,
        "market": market,
        "quotes": quotes_all,
        "charts": charts,
        "meta": {
            "today_count": sum(1 for s in signals if s["d"] == watch_date),
            "kind_count": len(SIGNAL_DEFS),
            "generated_by": "scripts/scan.py",
        },
    }
    return payload


def write_data_json(now=None):
    payload = build_payload(now)
    save_atomic(DATA_JSON, payload)
    return payload


# ------------------------------------------------------------------ history rollover (bars_base 갱신)
def maybe_rollover(base, delta, base_date, now):
    dates = sorted(d for d in delta if d > base_date)
    if len(dates) < ROLLOVER_DAYS:
        return base, delta
    codes = base.get("codes") or {}
    for code, rec in codes.items():
        rows = rec.get("d") or rec.get("p") or []
        rows = [list(r) for r in rows]
        for dt in dates:
            r2 = (delta.get(dt) or {}).get(code)
            if r2:
                rows.append([dt] + list(r2))
        if not rows:
            continue
        if rec.get("d"):
            rec["d"] = rows[-660:]
            Cd = [r[4] for r in rec["d"]]
            snap = {}
            for n in (5, 15, 33, 56, 112, 168, 224, 448):
                e = ema_mean_seed(Cd, n)
                snap[str(n)] = None if (not e or e[-1] is None) else round(e[-1], 3)
            rec["e"] = snap
            e5, e15 = ema_mean_seed(Cd, 5), ema_mean_seed(Cd, 15)
            d515 = None
            for i in range(len(Cd) - 1, max(len(Cd) - 90, 1), -1):
                if e5[i] is None or e15[i] is None:
                    continue
                if not (e5[i] > e15[i]):
                    d515 = len(Cd) - 1 - (i + 1)
                    break
            rec["x"] = d515
            for n in (168, 224):
                ee = ema_mean_seed(Cd, n)
                cnt = 0
                for i in range(len(Cd) - 120, len(Cd)):
                    if i < 1 or ee[i] is None or ee[i - 1] is None:
                        continue
                    if Cd[i] > ee[i] and Cd[i - 1] <= ee[i - 1]:
                        cnt += 1
                rec["u%d" % n] = cnt
        else:
            rec["p"] = rows[-320:]
    new_base_date = dates[-1]
    base["base_date"] = new_base_date
    base["built"] = now.isoformat(timespec="seconds")
    delta = {d: v for d, v in delta.items() if d <= new_base_date}
    tmp = BASE + ".tmp"
    with gzip.open(tmp, "wb", compresslevel=6) as f:
        f.write(json.dumps(base, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    os.replace(tmp, BASE)
    print("bars_base 갱신: 기준일 %s → %s" % (base_date, new_base_date))
    return base, delta


# ------------------------------------------------------------------ main scan
def main():
    ap = argparse.ArgumentParser(description="13대 검색식 실시간 포착 (GitHub Actions 독립 스캔)")
    ap.add_argument("--force", action="store_true", help="장 시간대 밖이어도 장중이면 실행")
    ap.add_argument("--limit", type=int, default=0, help="테스트용: 앞의 N종목만 계산")
    ap.add_argument("--no-charts", action="store_true", help="차트 이미지 생성 생략")
    ap.add_argument("--no-telegram", action="store_true", help="텔레그램 발송 생략")
    args = ap.parse_args()

    now = datetime.now(KST)
    today = now.strftime("%Y%m%d")
    wdate = now.strftime("%Y-%m-%d")
    hm = now.hour * 100 + now.minute
    is_close_sweep = (1520 <= hm <= 1600)

    if not args.force and (now.weekday() >= 5 or hm < 905 or hm > 1600):
        print("장 시간 외 — 스캔 생략 (%s)" % now.strftime("%Y-%m-%d %H:%M"))
        return 0

    # ----- state
    watch = read_json(WATCH, {}) or {}
    if not isinstance(watch, dict):
        watch = {}
    history = read_json(HISTORY, {}) or {}
    if not isinstance(history, dict):
        history = {}
    if watch.get("date") != wdate:
        if watch.get("date"):
            history[watch["date"]] = {k: watch.get(k, []) for k in SENT_KEYS}
            save_atomic(HISTORY, history, compact=False)
        watch = {
            "date": wdate, "sent_cm": [], "sent_bowl": [], "sent_riemann": [], "sent_pro": [],
            "sent_super_blue": [], "sent_super_conv": [], "sent_super_base": [], "sent_larry": [],
            "sent_new_month": [], "sent_turtle": [], "sent_ichimoku4": [], "sent_ichimoku_yang": [],
            "sent_riemann_sig1": [], "recent": watch.get("recent") or {},
        }
    for k in SENT_KEYS:
        if not isinstance(watch.get(k), list):
            watch[k] = []
    recent = watch.get("recent") if isinstance(watch.get("recent"), dict) else {}
    watch["recent"] = recent
    if is_close_sweep and watch.get("close_sweep_date") == wdate and not args.force:
        print("15:20~16:00 장 마감 일괄 포착 오늘 이미 완료 — 생략")
        return 0

    avoid_all = read_json(AVOID, {}) or {}
    avoid_items = avoid_all.get("items") if isinstance(avoid_all.get("items"), dict) else {}
    avoid_active = _active_avoid(avoid_items, now)

    base = read_gz_json(BASE)
    if not base or not base.get("codes"):
        print("state/bars_base.json.gz 가 없습니다 — 스캔할 일봉 데이터가 없어요.", file=sys.stderr)
        return 1
    codes = base["codes"]
    base_date = base["base_date"]

    delta_doc = read_json(DELTA, {}) or {}
    delta = delta_doc.get("dates") if isinstance(delta_doc.get("dates"), dict) else {}
    delta = dict(delta or {})

    # 결측 거래일 보충(장기 중단 복구)
    prev_day = now - timedelta(days=1)
    while prev_day.weekday() >= 5:
        prev_day -= timedelta(days=1)
    known = set(delta) | {base_date}
    max_known = max(known)
    if max_known < prev_day.strftime("%Y%m%d") and (now - prev_day).days <= 5:
        deadline = time.time() + 90
        got = {}

        def job(code):
            if time.time() > deadline:
                return code, None
            return code, fetch_daily(code, 30)

        with ThreadPoolExecutor(max_workers=16) as ex:
            for code, rows in ex.map(job, list(codes.keys())):
                if not rows:
                    continue
                for r in rows:
                    if base_date < r[0] < today:
                        got.setdefault(r[0], {})[code] = r[1:]
        for dt, m in got.items():
            delta.setdefault(dt, {}).update(m)

    delta_dates = sorted(d for d in delta if base_date < d < today)

    # bars_delta 가 오래 쌓였으면 먼저 bars_base 로 합쳐 기준일을 옮긴다 (오래 쉬다 다시 켜도 빈 날 없이 이어지게)
    if len(delta_dates) >= ROLLOVER_DAYS:
        try:
            base, delta = maybe_rollover(base, delta, base_date, now)
            codes = base["codes"]
            base_date = base["base_date"]
            delta_dates = sorted(d for d in delta if base_date < d < today)
        except Exception as e:
            print("bars_base 갱신 실패: %s" % e, file=sys.stderr)

    cl = list(codes.keys())
    if args.limit and args.limit > 0:
        cl = cl[:args.limit]
    batches = [cl[i:i + 60] for i in range(0, len(cl), 60)]

    def q(batch):
        url = "https://polling.finance.naver.com/api/realtime/domestic/stock/" + ",".join(batch)
        last = None
        for _ in range(2):
            try:
                req = urllib.request.Request(url, headers=H)
                with urllib.request.urlopen(req, timeout=15) as r:
                    return json.loads(r.read().decode())
            except Exception as e:
                last = e
                time.sleep(0.3)
        raise last

    live = {}
    with ThreadPoolExecutor(max_workers=8) as ex:
        for js in ex.map(q, batches):
            for x in js.get("datas", []):
                code = x.get("itemCode")
                if not code:
                    continue

                def num(k):
                    try:
                        return float(str(x.get(k)).replace(",", ""))
                    except Exception:
                        return None

                rise = (x.get("compareToPreviousPrice") or {}).get("name", "")
                sign = -1 if rise in ("FALLING", "LOWER_LIMIT") else 1
                raw_rate = x.get("fluctuationsRatio")
                try:
                    rate = sign * abs(float(str(raw_rate).replace(",", ""))) if raw_rate not in (None, "") else 0.0
                except Exception:
                    rate = 0.0
                live[code] = dict(
                    c=num("closePrice"), o=num("openPrice"), h=num("highPrice"), l=num("lowPrice"),
                    v=num("accumulatedTradingVolume"),
                    val=(parse_krw(x.get("accumulatedTradingValue")) or 0) / 1e8,
                    r=round(rate, 2), nm=x.get("stockName"), st=x.get("marketStatus"),
                )
    if len(live) < min(100, len(cl)):
        raise ValueError("시세 응답 부족: %d건" % len(live))
    open_cnt = sum(1 for x in live.values() if x["st"] == "OPEN")
    if not is_close_sweep and open_cnt < len(live) * 0.5:
        print("휴장일이거나 장 시간이 아니어서 스캔 생략 (OPEN %d / %d)" % (open_cnt, len(live)))
        return 0

    cands = {k: [] for k in CAPS.keys()}
    today_rows = {}

    for code in cl:
        rec = codes.get(code)
        qq = live.get(code)
        if not rec or not qq or not qq["c"] or qq["c"] <= 0:
            continue
        if not is_close_sweep and qq["st"] != "OPEN":
            continue
        if is_close_sweep and qq["st"] not in ("OPEN", "CLOSE", "CLOSED"):
            continue
        c = qq["c"]; o = qq["o"] or c; hi = qq["h"] or c; lo = qq["l"] or c
        vol = qq["v"] if qq["v"] and qq["v"] > 0 else 0
        row = [today, o, hi, lo, c, vol]
        today_rows[code] = [round(o, 4), round(hi, 4), round(lo, 4), round(c, 4), vol]

        rows = list(rec.get("p") or rec.get("d") or [])
        for dt in delta_dates:
            r2 = (delta.get(dt) or {}).get(code)
            if r2:
                rows.append([dt] + r2)
        rows.append(row)
        C = [r[4] for r in rows]; O = [r[1] for r in rows]; Hh = [r[2] for r in rows]
        Ll = [r[3] for r in rows]; V = [r[5] for r in rows]
        n = len(C)
        if n < 60:
            continue
        val_today = qq["val"] or (c * vol / 1e8)
        prev20 = rows[-21:-1]
        val20 = sum(r[4] * r[5] for r in prev20) / max(1, len(prev20)) / 1e8

        # ⑪ 일목4선돌파 (일목균형표 9·26·52, 독립 유동성 기준: 당일 거래대금 10억↑)
        if val_today >= 10 and n >= 78:
            tenk = [0.0] * n; kij = [0.0] * n; spanA = [0.0] * n; spanB = [0.0] * n
            for _i in range(n):
                _h9 = max(Hh[max(0, _i - 8):_i + 1]); _l9 = min(Ll[max(0, _i - 8):_i + 1])
                _h26 = max(Hh[max(0, _i - 25):_i + 1]); _l26 = min(Ll[max(0, _i - 25):_i + 1])
                _h52 = max(Hh[max(0, _i - 51):_i + 1]); _l52 = min(Ll[max(0, _i - 51):_i + 1])
                tenk[_i] = (_h9 + _l9) / 2.0
                kij[_i] = (_h26 + _l26) / 2.0
                spanA[_i] = (tenk[_i] + kij[_i]) / 2.0
                spanB[_i] = (_h52 + _l52) / 2.0
            _t = n - 1
            _rise4 = (tenk[_t] > tenk[_t - 1] and kij[_t] > kij[_t - 1]
                      and spanA[_t] > spanA[_t - 1] and spanB[_t] > spanB[_t - 1])
            _csb, _csb_p = spanB[_t - 25], spanB[_t - 26]
            _tk_cross = (tenk[_t - 1] <= _csb_p and tenk[_t] > _csb)
            _kj_cross = (kij[_t - 1] <= _csb_p and kij[_t] > _csb)
            _both_cross = _tk_cross and _kj_cross
            _one_cross = (tenk[_t] > _csb and kij[_t] > _csb and (_tk_cross or _kj_cross))
            if _rise4 and (_both_cross or _one_cross):
                _mode = "동시돌파" if _both_cross else ("전환돌파" if _tk_cross else "기준돌파")
                cands["ichimoku4"].append(dict(
                    kind="ichimoku4", code=code, name=rec["n"], mk=rec["m"], price=c,
                    ratio=qq["r"], mode=_mode,
                    tenkan=round(tenk[_t], 1), tenkan_prev=round(tenk[_t - 1], 1),
                    kijun=round(kij[_t], 1), kijun_prev=round(kij[_t - 1], 1),
                    span_a=round(spanA[_t], 1), span_b=round(spanB[_t], 1),
                    cloud2=round(_csb, 1), cloud2_prev=round(_csb_p, 1),
                    val=round(val_today, 1), val20=round(val20, 1), score=val_today))

        # ⑫ 일목-양운전환 (일목균형표 9·26·52, 키움 shift 25 · 거래대금 하한 없음)
        if "e" in rec and n >= 78:
            tenk_y = [0.0] * n; kij_y = [0.0] * n; sA_y = [0.0] * n; sB_y = [0.0] * n
            for _i in range(n):
                _s9 = max(0, _i - 8); _s26 = max(0, _i - 25); _s52 = max(0, _i - 51)
                tenk_y[_i] = (max(Hh[_s9:_i + 1]) + min(Ll[_s9:_i + 1])) / 2.0
                kij_y[_i] = (max(Hh[_s26:_i + 1]) + min(Ll[_s26:_i + 1])) / 2.0
                sA_y[_i] = (tenk_y[_i] + kij_y[_i]) / 2.0
                sB_y[_i] = (max(Hh[_s52:_i + 1]) + min(Ll[_s52:_i + 1])) / 2.0
            _t = n - 1
            _cA = sA_y[_t - 25]; _cB = sB_y[_t - 25]
            _common = (tenk_y[_t] > tenk_y[_t - 1] and kij_y[_t] > kij_y[_t - 1]
                       and C[_t] > max(_cA, _cB) and C[_t] > Hh[_t - 1])
            if _common:
                _yang = (sA_y[_t - 1] <= sB_y[_t - 1] and sA_y[_t] > sB_y[_t])
                if _yang:
                    _four = (sA_y[_t] > sA_y[_t - 1] and sB_y[_t] > sB_y[_t - 1])
                    _ymode = "양운전환+4선" if _four else "양운전환"
                    cands["ichimoku_yang"].append(dict(
                        kind="ichimoku_yang", code=code, name=rec["n"], mk=rec["m"],
                        price=c, ratio=qq["r"], mode=_ymode, yang=_yang, four=_four,
                        tenkan=round(tenk_y[_t], 1), tenkan_prev=round(tenk_y[_t - 1], 1),
                        kijun=round(kij_y[_t], 1), kijun_prev=round(kij_y[_t - 1], 1),
                        span_a=round(sA_y[_t], 1), span_b=round(sB_y[_t], 1),
                        cloud_a=round(_cA, 1), cloud_b=round(_cB, 1),
                        val=round(val_today, 1), val20=round(val20, 1), score=val_today))

        # ⑬ 리만 신호1_바닥변곡 (p1=7 p2=13 p3=23 p4=29 k=0.608)
        if rec.get("d") and n >= 60:
            rs_p1, rs_p2, rs_p3, rs_p4, rs_k = 7, 13, 23, 29, 0.608
            rs_e1 = ema_series(C, rs_p1); rs_e2 = ema_series(C, rs_p2)
            rs_e3 = ema_series(C, rs_p3); rs_e4 = ema_series(C, rs_p4)
            FZ = [rs_e1[i] * 0.58 + rs_e2[i] * 0.42 for i in range(n)]
            SZ = [rs_e3[i] * 0.53 + rs_e4[i] * 0.47 for i in range(n)]
            ZM = [FZ[i] - SZ[i] for i in range(n)]
            tr_rs = [Hh[0] - Ll[0]]
            for i in range(1, n):
                pc = C[i - 1]
                tr_rs.append(max(Hh[i] - Ll[i], abs(Hh[i] - pc), abs(Ll[i] - pc)))
            atr_rs = [0.0] * n
            rs_run = 0.0
            for i in range(n):
                rs_run += tr_rs[i]
                if i >= rs_p4:
                    rs_run -= tr_rs[i - rs_p4]
                atr_rs[i] = rs_run / min(i + 1, rs_p4)
            Bot = [0.0] * n
            rs_bot = None
            for i in range(n):
                rs_val = SZ[i] - atr_rs[i] * rs_k
                rs_cd = (i > 0 and ZM[i - 1] >= 0 and ZM[i] < 0)
                if rs_cd or rs_bot is None:
                    rs_bot = rs_val
                elif rs_val < rs_bot:
                    rs_bot = rs_val
                Bot[i] = rs_bot
            St = [1 if FZ[i] > Bot[i] else 0 for i in range(n)]
            Lch = [0] * n
            rs_cnt = 0
            for i in range(n):
                if i > 0 and St[i - 1] == 0 and St[i] == 1:
                    rs_cnt = 0
                if St[i] == 1 and C[i] > FZ[i] and C[i] > O[i]:
                    rs_cnt += 1
                Lch[i] = St[i] * rs_cnt
            if n > 1 and Lch[-2] == 0 and Lch[-1] >= 1:
                cands["riemann_sig1"].append(dict(
                    kind="riemann_sig1", code=code, name=rec["n"], mk=rec["m"],
                    price=c, ratio=qq["r"], fz=round(FZ[-1], 1), sz=round(SZ[-1], 1),
                    bot=round(Bot[-1], 1), lch=Lch[-1], st=St[-1],
                    val=round(val_today, 1), val20=round(val20, 1), score=val_today))

        if not (val_today >= 15 or val20 >= 20) or rec.get("mc", 0) < 300:
            continue

        # ① cm슬랭 구름위
        CM = []; DM = []; BAL = []; JK = []
        for i in range(n):
            s = max(0, i - 19)
            up_c = [C[j] for j in range(s, i + 1) if C[j] > O[j]]
            dn_c = [C[j] for j in range(s, i + 1) if C[j] < O[j]]
            up_v = 0.0; dn_v = 0.0; tot_v = 0.0; up_val = 0.0; dn_val = 0.0
            for j in range(s, i + 1):
                if C[j] > O[j]:
                    up_v += V[j]; up_val += C[j] * V[j]
                elif C[j] < O[j]:
                    dn_v += V[j]; dn_val += C[j] * V[j]
                tot_v += V[j]
            CM.append(sum(up_c) / len(up_c) if up_c else C[s])
            DM.append(sum(dn_c) / len(dn_c) if dn_c else C[s])
            BAL.append((up_v - dn_v) / tot_v * 100 if tot_v > 0 else 0.0)
            JK.append(up_val / (up_val + dn_val) * 100 if (up_val + dn_val) > 0 else 50.0)
        jk6 = ema_series(JK, 6)
        jk9 = ema_series(JK, 9)
        cm_sig1 = (BAL[-1] > 0 or JK[-1] > jk6[-1])          # (CM Sling 그냥사)신호: 기간20·시그널6
        cm_sig2 = (JK[-1] > 50 and JK[-1] > jk9[-1])         # CM 돌파 대금 우위: 기간20·시그널9
        if C[-1] > CM[-1] and C[-2] <= CM[-2] and CM[-1] > DM[-1] and (cm_sig1 or cm_sig2):
            sig_tags = []
            if cm_sig1:
                sig_tags.append("그냥사")
            if cm_sig2:
                sig_tags.append("대금우위")
            cands["cm"].append(dict(
                kind="cm", code=code, name=rec["n"], mk=rec["m"], price=c, ratio=qq["r"],
                cm=round(CM[-1], 1), dm=round(DM[-1], 1), bal=round(BAL[-1], 1),
                jk=round(JK[-1], 1), jkb=round(jk6[-1], 2), jkb9=round(jk9[-1], 2),
                cm_sig="+".join(sig_tags),
                val=round(val_today, 1), val20=round(val20, 1), score=val_today))

        # ③ 리만슈트맥스 먼저나옴 — "노란선이 위에서 아래로 뚝 내려오는 날" 자리
        e5 = ema_series(C, 5); e10 = ema_series(C, 10); e20 = ema_series(C, 20)
        e12 = ema_series(C, 12); e26 = ema_series(C, 26); e60 = ema_series(C, 60)
        up = dn = None; y = [None] * n; cross_idx = []
        for i in range(n):
            m = e12[i] - e26[i]
            if i > 0:
                pm = e12[i - 1] - e26[i - 1]
                if pm <= 0 < m:
                    up = e26[i]; cross_idx.append(i)
                elif pm >= 0 > m:
                    dn = e26[i]
            if up is not None:
                up = max(up, e26[i])
            if dn is not None:
                dn = min(dn, e26[i])
            if up is not None and dn is not None:
                y[i] = (up + dn) / 2
        if y[-1] is not None and cross_idx:
            ci = cross_idx[-1]
            days_cu = n - 1 - ci
            if days_cu <= 1 and ci >= 1 and y[ci - 1] is not None and y[ci] is not None and y[ci - 1] > 0:
                ydrop = (y[ci] / y[ci - 1] - 1) * 100
                mas_c = [e5[ci], e10[ci], e20[ci], e26[ci], e60[ci]]
                conv_c = (max(mas_c) - min(mas_c)) / min(mas_c) * 100
                hi120_c = max(Hh[max(0, ci - 119):ci + 1])
                dd_c = (C[ci] / hi120_c - 1) * 100
                cy_c = (C[ci] / y[ci] - 1) * 100
                cy_now = (C[-1] / y[-1] - 1) * 100
                if (ydrop <= -5 and e5[ci] > e10[ci] > e20[ci] and C[ci] > O[ci]
                        and 0 < cy_c <= 25 and conv_c <= 10 and dd_c <= -15
                        and e5[-1] > e10[-1] > e20[-1] and cy_now > 0):
                    cands["riemann"].append(dict(
                        kind="riemann", code=code, name=rec["n"], mk=rec["m"], price=c,
                        ratio=qq["r"], yellow=round(y[-1]), cy=round(cy_now, 1),
                        cy_cross=round(cy_c, 1), ydrop=round(ydrop, 1),
                        conv=round(conv_c, 1), dd=round(dd_c, 1),
                        macd_cu=days_cu, cross_date=str(rows[ci][0]),
                        val=round(val_today, 1), val20=round(val20, 1), score=val_today))

        # ④ PRO 이격도
        e25 = ema_series(C, 25)
        D = [C[i] / e25[i] * 100 for i in range(n)]
        S1 = []; S2 = []
        for i in range(n):
            w9 = D[max(0, i - 8):i + 1]; w26 = D[max(0, i - 25):i + 1]; w52 = D[max(0, i - 51):i + 1]
            S1.append((max(w9) + min(w9) + max(w26) + min(w26)) / 4)
            S2.append((max(w52) + min(w52)) / 2)
        th = [S1[i] - S2[i] for i in range(n)]
        pink = [x >= 0 for x in th]
        flip = None
        for i in range(n - 1, max(0, n - 90), -1):
            if pink[i] != pink[i - 1]:
                flip = i
                break
        pro_ok = False
        if pink[-1]:
            d_since = (n - 1 - flip) if flip is not None else 999
            gr = 0; j = (flip - 1) if flip else -1
            while j >= 0 and not pink[j]:
                gr += 1; j -= 1
            pro_ok = (d_since == 0 and 0 <= th[-1] <= 2.5 and gr >= 10)
        else:
            gr = 0; j = n - 1
            while j >= 0 and not pink[j]:
                gr += 1; j -= 1
            pro_ok = (-0.15 <= th[-1] < 0 and gr >= 10)
        if pro_ok:
            cands["pro"].append(dict(
                kind="pro", code=code, name=rec["n"], mk=rec["m"], price=c, ratio=qq["r"],
                s1=round(S1[-1], 2), s2=round(S2[-1], 2), thick=round(th[-1], 2),
                pink=pink[-1], green_days=gr, val=round(val_today, 1),
                val20=round(val20, 1), score=val_today))

        # ⑤ 1- 슈퍼 파란신호
        tr_u = [0.0] * n
        tr_u[0] = Hh[0] - Ll[0]
        for i in range(1, n):
            pc = C[i - 1]
            tr_u[i] = max(Hh[i] - Ll[i], max(abs(Hh[i] - pc), abs(Ll[i] - pc)))
        atr_u = [0.0] * n
        _a = 2.0 / 11.0
        atr_u[0] = tr_u[0]
        for i in range(1, n):
            atr_u[i] = atr_u[i - 1] + _a * (tr_u[i] - atr_u[i - 1])
        up_b = [(Hh[i] + Ll[i]) / 2.0 + 3.0 * atr_u[i] for i in range(n)]
        dn_b = [(Hh[i] + Ll[i]) / 2.0 - 3.0 * atr_u[i] for i in range(n)]
        st_u = [None] * n
        for i in range(1, n):
            if C[i] > up_b[i - 1]:
                st_u[i] = dn_b[i]
            elif C[i] < dn_b[i - 1]:
                st_u[i] = up_b[i]
            else:
                st_u[i] = dn_b[i]
        if n >= 15:
            w14 = C[-14:]
            _xb = 6.5
            _den = sum((x - _xb) ** 2 for x in range(14))
            _yb = sum(w14) / 14.0
            _sl = sum((x - _xb) * (w14[x] - _yb) for x in range(14)) / _den
            tsf_u = _yb + _sl * (13 - _xb)
        else:
            tsf_u = None
        cond_st_u = (st_u[-2] is not None and C[-2] <= st_u[-2] and C[-1] > st_u[-1])
        cond_ma_u = (tsf_u is not None and C[-2] <= e20[-2] and C[-1] > e20[-1] and C[-1] > tsf_u)
        if (cond_st_u or cond_ma_u) and C[-1] > O[-1]:
            cands["super_blue"].append(dict(
                kind="super_blue", code=code, name=rec["n"], mk=rec["m"], price=c,
                ratio=qq["r"], st=round(st_u[-1], 1), st_prev=round(st_u[-2], 1),
                m20=round(e20[-1], 1), tsf=round(tsf_u, 1) if tsf_u is not None else None,
                val=round(val_today, 1), val20=round(val20, 1), score=val_today))

        # ⑥ 2- 슈퍼 수렴신호 (short=12, long=26, 기간=20 지수)
        mcd = [e12[i] - e26[i] for i in range(n)]
        m1_u = [None] * n; m2_u = [None] * n
        cu1 = [False] * n; cu2 = [False] * n; cnd = [False] * n
        _lu = _ld = -1
        _hi = _lo = None
        for i in range(n):
            if i >= 1:
                if mcd[i - 1] <= 0 < mcd[i]:
                    _lu = i; _hi = e20[i]
                elif _hi is not None:
                    _hi = max(_hi, e20[i])
                if mcd[i - 1] >= 0 > mcd[i]:
                    _ld = i; _lo = e20[i]
                elif _lo is not None:
                    _lo = min(_lo, e20[i])
            m1_u[i] = _hi; m2_u[i] = _lo
            if i >= 1:
                if _hi is not None and m1_u[i - 1] is not None and C[i] > m1_u[i] and C[i - 1] <= m1_u[i - 1]:
                    cu1[i] = True
                if _lo is not None and m2_u[i - 1] is not None and C[i] > m2_u[i] and C[i - 1] <= m2_u[i - 1]:
                    cu2[i] = True
                cnd[i] = bool(cu1[i] or (cu2[i] and e20[i] > e20[i - 1]))
        ub_u = [None] * n
        _lastc = None; _lc_idx = None
        for i in range(n):
            if cnd[i]:
                _lastc = C[i]; _lc_idx = i
            ub_u[i] = _lastc
        if (n >= 2 and ub_u[-1] is not None and ub_u[-2] is not None
                and C[-1] > ub_u[-1] and C[-2] <= ub_u[-2]):
            cands["super_conv"].append(dict(
                kind="super_conv", code=code, name=rec["n"], mk=rec["m"], price=c,
                ratio=qq["r"], uper=round(ub_u[-1], 1),
                cond_days=(n - 1 - _lc_idx) if _lc_idx is not None else None,
                m20=round(e20[-1], 1), m1=round(_hi, 1) if _hi is not None else None,
                m2=round(_lo, 1) if _lo is not None else None,
                val=round(val_today, 1), val20=round(val20, 1), score=val_today))

        # ⑦ 슈퍼트렌드바닥돌파
        mcd_sb = [e12[i] - e26[i] for i in range(n)]
        base_sb = [None] * n
        _cur_base = None
        for i in range(1, n):
            if mcd_sb[i - 1] > 0 and mcd_sb[i] <= 0:
                _cur_base = e26[i]
            elif _cur_base is not None:
                _cur_base = min(_cur_base, e26[i])
            base_sb[i] = _cur_base
        if base_sb[-2] is not None and base_sb[-1] is not None:
            e6_sb = ema_series(C, 6); e7_sb = ema_series(C, 7); e8_sb = ema_series(C, 8)
            hit_sb = [nn for nn, ee in ((5, e5), (6, e6_sb), (7, e7_sb), (8, e8_sb))
                      if ee[-2] <= base_sb[-2] and ee[-1] > base_sb[-1]]
            vol20_sb = sum(V[-21:-1]) / 20.0 if n >= 21 else 0.0
            v20_ok_sb = vol20_sb > 0 and V[-1] >= vol20_sb * 1.2
            if (hit_sb and C[-1] > CM[-1] and mcd_sb[-1] > mcd_sb[-2] > mcd_sb[-3]
                    and (v20_ok_sb or val_today >= 30)):
                cands["super_base"].append(dict(
                    kind="super_base", code=code, name=rec["n"], mk=rec["m"],
                    price=c, ratio=qq["r"], base=round(base_sb[-1], 1),
                    base_prev=round(base_sb[-2], 1), ema_hit=hit_sb,
                    cm=round(CM[-1], 1), dm=round(DM[-1], 1),
                    macd=round(mcd_sb[-1], 1), macd_prev=round(mcd_sb[-2], 1),
                    macd_prev2=round(mcd_sb[-3], 1),
                    vratio=round(V[-1] / vol20_sb, 2) if vol20_sb > 0 else None,
                    vol20=int(vol20_sb) if vol20_sb > 0 else 0,
                    val=round(val_today, 1), val20=round(val20, 1), score=val_today))

        # ⑧ 래리윌리암스 월시초가 기준선 (K=0.5)
        l_line = [None] * n
        _lpm = None
        _lmo = _lmh = _lml = None
        _lpmh = _lpml = None
        for i in range(n):
            _lym = str(rows[i][0])[:6]
            _l_o = O[i]; _l_h = Hh[i]; _l_l = Ll[i]
            if _lpm is not None and _lym != _lpm:
                _lpmh, _lpml = _lmh, _lml
                _lmo, _lmh, _lml = _l_o, _l_h, _l_l
            elif _lpm is None:
                _lmo, _lmh, _lml = _l_o, _l_h, _l_l
            else:
                if _l_h > _lmh:
                    _lmh = _l_h
                if _l_l < _lml:
                    _lml = _l_l
            _lpm = _lym
            if _lpmh is not None and _lpml is not None:
                l_line[i] = _lmo + (_lpmh - _lpml) * 0.5
        if (n >= 2 and l_line[-2] is not None and l_line[-1] is not None
                and C[-2] <= l_line[-2] and C[-1] > l_line[-1]):
            cands["larry"].append(dict(
                kind="larry", code=code, name=rec["n"], mk=rec["m"], price=c,
                ratio=qq["r"], line=round(l_line[-1], 1),
                line_prev=round(l_line[-2], 1), mo=round(_lmo, 1),
                pmh=round(_lpmh, 1), pml=round(_lpml, 1),
                val=round(val_today, 1), val20=round(val20, 1), score=val_today))

        # ⑨ new월시초돌파
        nm_line = [None] * n
        _nm_a3 = None
        _nm_cur = None
        _nm_prev_m = None
        for i in range(n):
            _nm_m = int(str(rows[i][0])[4:6])
            _nm_chg = _nm_prev_m is not None and _nm_m != _nm_prev_m
            if _nm_chg:
                _nm_cur = _nm_a3
            if _nm_chg and _nm_m != 12:
                _nm_a3 = Hh[i]
            else:
                _nm_a3 = Hh[i] if _nm_a3 is None else max(_nm_a3, Hh[i])
            _nm_prev_m = _nm_m
            nm_line[i] = _nm_cur
        if (n >= 2 and nm_line[-2] is not None and nm_line[-1] is not None
                and C[-2] <= nm_line[-2] and C[-1] > nm_line[-1]):
            cands["new_month"].append(dict(
                kind="new_month", code=code, name=rec["n"], mk=rec["m"], price=c,
                ratio=qq["r"], line=round(nm_line[-1], 1),
                line_prev=round(nm_line[-2], 1),
                val=round(val_today, 1), val20=round(val20, 1), score=val_today))

        # ⑩ 터틀 신호 (거래량기간 20 · 기간2 10 · 배수 2 · 종류 지수 · 기간 14)
        tt_n = 14; tt_g2 = 10; tt_vp = 20; tt_mul = 2.0
        e14_tt = ema_series(C, tt_n)
        tr_tt = [0.0] * n
        tr_tt[0] = Hh[0] - Ll[0]
        for i in range(1, n):
            pc = C[i - 1]
            tr_tt[i] = max(Hh[i] - Ll[i], max(abs(pc - Hh[i]), abs(pc - Ll[i])))
        atr_tt = [0.0] * n
        tt_run = 0.0
        for i in range(n):
            tt_run += tr_tt[i]
            if i >= tt_n:
                tt_run -= tr_tt[i - tt_n]
            atr_tt[i] = tt_run / min(i + 1, tt_n)
        ex_tt = [0.0] * n
        for i in range(n):
            ex_tt[i] = 0.0 if atr_tt[i] <= 0 else (C[i] - e14_tt[i]) / atr_tt[i]

        def tt_upper(i):
            s = max(0, i - tt_g2)
            return max(Hh[s:i]) if i > s else Hh[i]

        def tt_valid_low(i):
            s = max(0, i - tt_vp + 1)
            thr = (sum(V[s:i + 1]) / (i + 1 - s)) * tt_mul / 100.0
            up_i = tt_upper(i)
            return Ll[i] if V[i] >= thr else up_i

        if n >= tt_g2 + 3:
            t_i = n - 1
            s_lo = t_i - tt_g2
            lows_tt = [tt_valid_low(k) for k in range(s_lo, t_i)]
            jh_tt = min(lows_tt)
            ll_tt = min(Ll[s_lo:t_i])
            up_t = tt_upper(t_i)
            vlow_t = jh_tt if jh_tt < up_t else ll_tt
            cu_m2 = (ex_tt[t_i - 1] <= -2 and ex_tt[t_i] > -2)
            cu_m1 = (ex_tt[t_i - 1] <= -1 and ex_tt[t_i] > -1)
            if cu_m2 or (cu_m1 and vlow_t < Ll[t_i]):
                cands["turtle"].append(dict(
                    kind="turtle", code=code, name=rec["n"], mk=rec["m"], price=c,
                    ratio=qq["r"], atr=round(ex_tt[t_i], 2),
                    atr_prev=round(ex_tt[t_i - 1], 2), vlow=round(vlow_t, 1),
                    upper=round(up_t, 1), val=round(val_today, 1),
                    val20=round(val20, 1), score=val_today))

        # ② 밥그릇 3번자리
        d_rows = rec.get("d")
        if d_rows and val20 >= 30 and rec.get("mc", 0) >= 300 and c >= 1000:
            rows2 = list(d_rows)
            for dt in delta_dates:
                r2 = (delta.get(dt) or {}).get(code)
                if r2:
                    rows2.append([dt] + r2)
            rows2.append(row)
            C2 = [r[4] for r in rows2]; H2 = [r[2] for r in rows2]; L2 = [r[3] for r in rows2]
            m2 = len(C2)
            if m2 >= 460:
                E = {}
                ok_snap = True
                for nn in (5, 15, 33, 56, 112, 168, 224, 448):
                    s0 = (rec.get("e") or {}).get(str(nn))
                    if s0 is None:
                        ok_snap = False
                        break
                    k = 2.0 / (nn + 1)
                    v = s0
                    for dt in delta_dates:
                        r2 = (delta.get(dt) or {}).get(code)
                        if r2:
                            v = r2[3] * k + v * (1 - k)
                    E[nn] = v * (1 - k) + C2[-1] * k
                    E["b%d" % nn] = v
                if ok_snap:
                    def hh(v, w):
                        return max(v[-w:])

                    def ll(v, w):
                        return min(v[-w:])

                    conv9 = (hh(H2, 9) + ll(L2, 9)) / 2
                    base26 = (hh(H2, 26) + ll(L2, 26)) / 2
                    conv9p = (hh(H2[:-1], 9) + ll(L2[:-1], 9)) / 2
                    kk = m2 - 27
                    s1_26 = ((max(H2[kk - 8:kk + 1]) + min(L2[kk - 8:kk + 1])) / 2
                             + (max(H2[kk - 25:kk + 1]) + min(L2[kk - 25:kk + 1])) / 2) / 2
                    s2_26 = (max(H2[kk - 51:kk + 1]) + min(L2[kk - 51:kk + 1])) / 2
                    top = max(s1_26, s2_26); bot = min(s1_26, s2_26)
                    cur_thick = (top - bot) / C2[-1] * 100
                    f1 = (conv9 + base26) / 2
                    f2 = (hh(H2, 52) + ll(L2, 52)) / 2
                    fwd_thick = (max(f1, f2) - min(f1, f2)) / C2[-1] * 100
                    ma20 = sum(C2[-20:]) / 20
                    common = (cur_thick <= 10 and fwd_thick <= 4 and C2[-1] > top and C2[-1] > s2_26
                              and conv9 >= base26 * 0.985 and C2[-1] > ma20)
                    hi400 = hh(H2, 400); lo400 = ll(L2, 400)
                    impulse = lo400 > 0 and (hi400 / lo400) >= 1.5
                    hi300 = hh(H2, 300); lo300 = ll(L2, 300)
                    dd300 = (C2[-1] / hi300 - 1) * 100
                    up_low = (C2[-1] / lo300 - 1) * 100 if lo300 > 0 else 0
                    short_align = E[5] > E[15] > E[33]
                    d515 = rec.get("x")
                    if d515 is not None:
                        d515 += 1 + len(delta_dates)
                    types = []
                    if (common and impulse and dd300 <= -30 and up_low >= 5
                            and E[448] > E[224] > E[168] > E[112] > E[56]
                            and (E[448] - E[56]) / E[448] * 100 <= 15
                            and 0.90 <= C2[-1] / E[224] <= 1.15
                            and (rec.get("u168", 0) + rec.get("u224", 0)
                                 + (1 if C2[-1] > E[168] and C[-2] <= E["b168"] else 0)
                                 + (1 if C2[-1] > E[224] and C[-2] <= E["b224"] else 0)) >= 2
                            and short_align and d515 is not None and d515 <= 40 and conv9 > conv9p):
                        types.append("A")
                    if (common and impulse and (C2[-1] / hh(H2, 60) - 1) >= -12
                            and C2[-1] > E[168] and C2[-1] > E[224] and short_align
                            and val_today >= val20 * 1.5):
                        types.append("B")
                    if (val20 > 0 and val_today >= val20 * 3 and val_today >= 50
                            and C2[-1] > E[168] and C2[-1] > top and C2[-1] > conv9
                            and dd300 <= -8 and (C2[-1] / hh(H2, 60) - 1) >= -10):
                        types.append("C")
                    if types:
                        cands["bowl"].append(dict(
                            kind="bowl", code=code, name=rec["n"], mk=rec["m"], price=c,
                            ratio=qq["r"], types=types, thick=round(cur_thick, 1),
                            fwd=round(fwd_thick, 1), e448=round(E[448]), e224=round(E[224]),
                            vs224=round((C2[-1] / E[224] - 1) * 100, 1),
                            dd300=round(dd300, 1),
                            vs60=round((C2[-1] / hh(H2, 60) - 1) * 100, 1),
                            vratio=round(val_today / val20, 1) if val20 else None,
                            val=round(val_today, 1), val20=round(val20, 1),
                            score=val_today))

    # ----- 오늘 봉 저장 (다음 거래일 계산용)
    try:
        d = dict(delta)
        d[today] = today_rows
        for dt in list(d):
            if dt < (now - timedelta(days=30)).strftime("%Y%m%d"):
                d.pop(dt, None)
        save_atomic(DELTA, {"dates": d})
        delta = d
    except Exception as e:
        print("delta 저장 실패: %s" % e, file=sys.stderr)

    # ----- 포착 종목 이름 저장
    try:
        nx = read_json(NAMES_EXTRA, {}) or {}
        if not isinstance(nx, dict):
            nx = {}
        nx_changed = False
        for _kind, _lst in cands.items():
            for _r in _lst:
                _c = _r.get("code"); _n = _r.get("name")
                if _c and _n and nx.get(_c) != _n:
                    nx[_c] = _n; nx_changed = True
        if nx_changed:
            save_atomic(NAMES_EXTRA, nx)
    except Exception as e:
        print("names_extra 저장 실패: %s" % e, file=sys.stderr)

    # ----- 신규 포착 선별 (기존 check.sh 와 같은 규칙: 오늘 발송분·14일 recent·14일 avoid 제외, 종류별 상한)
    pending = []
    notsel = {}
    for kind, lst in cands.items():
        sent = set(watch.get("sent_" + kind, []))
        fresh = []
        if kind == "ichimoku_yang":
            ordered = sorted(lst, key=lambda x: (-(1 if x.get("yang") else 0), -x["score"]))
        else:
            ordered = sorted(lst, key=lambda x: -x["score"])
        for r in ordered:
            code = r["code"]
            if code in sent:
                continue
            rc = recent.get(kind + ":" + code)
            if rc and norm_date(rc.get("d")) >= (now - timedelta(days=RECENT_DAYS)).strftime("%Y%m%d"):
                continue
            if code in avoid_active:
                continue
            fresh.append(r)
        notsel[kind] = len(fresh)
        pending.extend(fresh[:CAPS[kind]])

    if is_close_sweep:
        watch["close_sweep_date"] = wdate

    # ----- 단순 키워드 1차 필터 + 텔레그램 발송
    sectors = read_json(SECTORS, {}) or {}
    materials = read_json(MATERIALS, {}) or {}
    enriched = enrich_news(pending) if pending else {}
    sent_items, held_items = [], []
    for r in pending:
        code = r["code"]
        info = enriched.get(code) or {}
        r["news"] = info.get("news") or []
        neg = info.get("neg") or []
        if neg and not info.get("pos"):
            r["risk"] = ", ".join(neg[:2])
            held_items.append(r)
            continue
        if info.get("pos"):
            r["mat"] = str(info.get("mat_title") or "")[:140]
            r["mat_type"] = info.get("mat_type") or "expected"
            if code not in materials and r["mat"]:
                materials[code] = "뉴스: " + r["mat"]
        sent_items.append(r)

    sent_kinds_msg = []
    if sent_items and not args.no_telegram:
        msg = build_telegram_html(sent_items, sectors, {})
        ok, err = send_telegram_html(msg)
        print("텔레그램 발송 %s (건수 %d) %s" % ("성공" if ok else "생략/실패", len(sent_items), err))
        if ok:
            sent_kinds_msg = sorted({r["kind"] for r in sent_items})
    elif sent_items and args.no_telegram:
        print("텔레그램 발송 생략(--no-telegram): 신규 %d건" % len(sent_items))

    # ----- state 갱신: pending 처리분(발송+보류 모두) sent 기록, avoid 등록, caught 상세 저장
    caught_doc = read_json(CAUGHT, {}) or {}
    caught_dates = caught_doc.get("dates") if isinstance(caught_doc.get("dates"), dict) else {}
    caught_dates = dict(caught_dates or {})
    today_list = [it for it in (caught_dates.get(wdate) or []) if isinstance(it, dict)]

    for r in pending:
        key = "sent_" + r["kind"]
        if r["code"] not in watch[key]:
            watch[key].append(r["code"])
        recent[r["kind"] + ":" + r["code"]] = {"d": today}
        is_held = any(h is r for h in held_items)
        note = ""
        if is_held:
            note = "키워드 주의(보류): " + r.get("risk", "")
            avoid_items[r["code"]] = {"d": today, "why": "키워드 1차 필터: " + r.get("risk", "")}
        elif r["kind"] == "bowl":
            types = r.get("types") or []
            note = "밥그릇 " + "/".join(("🚀 " if t == "C" else "") + t + "형" for t in types)
        elif r.get("mat"):
            note = "뉴스 키워드: " + r["mat"][:80]
        today_list.append({
            "c": r["code"], "s": r["kind"], "p": round(float(r.get("price") or 0), 1),
            "r": r.get("ratio"), "n": note,
        })

    # caught: 최근 25일만 보관
    caught_dates.pop(wdate, None)
    caught_dates[wdate] = today_list
    for dt in sorted(caught_dates.keys()):
        if dt < (now - timedelta(days=25)).strftime("%Y-%m-%d"):
            caught_dates.pop(dt, None)
    save_atomic(CAUGHT, {"dates": caught_dates})

    if held_items or sent_items:
        save_atomic(AVOID, {"updated": wdate, "items": avoid_items})
    if materials:
        save_atomic(MATERIALS, materials)

    # recent 오래된 것 정리
    for code_key in list(recent):
        if norm_date((recent[code_key] or {}).get("d")) < (now - timedelta(days=RECENT_DAYS)).strftime("%Y%m%d"):
            recent.pop(code_key, None)

    watch["pending"] = []
    watch["observed_at"] = now.isoformat(timespec="seconds")
    save_atomic(WATCH, watch)

    # ----- 시장 지수·관심종목 시세 스냅숏 (정적 페이지 히어로 카드용)
    try:
        mk = {"updated_at": now.isoformat(timespec="seconds")}
        for idx in ("KOSPI", "KOSDAQ"):
            try:
                jd = get_json("https://m.stock.naver.com/api/index/%s/basic" % idx, H_MOB, timeout=8)
                rate = float(str(jd.get("fluctuationsRatio", "0")).replace(",", ""))
                if (jd.get("compareToPreviousPrice") or {}).get("name") in ("FALLING", "LOWER_LIMIT"):
                    rate = -abs(rate)
                mk[idx.lower()] = {"name": jd.get("stockName", idx), "price": str(jd.get("closePrice", "-")), "rate": rate}
            except Exception:
                pass
        try:
            jd = get_json("https://m.stock.naver.com/front-api/marketIndex/productDetail?category=exchange&reutersCode=FX_USDKRW", H_MOB, timeout=8)
            res = jd.get("result") or {}
            if res.get("closePrice"):
                mk["usdkrw"] = {"price": res.get("closePrice"), "rate": res.get("fluctuationsRatio", "0")}
        except Exception:
            pass
        if len(mk) > 1:
            save_atomic(MARKET, mk)
    except Exception as e:
        print("market 스냅숏 실패: %s" % e, file=sys.stderr)

    # 관심종목+오늘 포착 종목 시세 스냅숏
    try:
        qcodes = set(DEFAULT_WATCHLIST)
        for v in watch.values():
            if isinstance(v, list) and v and isinstance(v[0], str) and len(v[0]) == 6:
                qcodes.update(v)
        qcodes.update(it.get("c") for it in today_list if it.get("c"))
        qcodes = sorted(c for c in qcodes if c in codes)
        qsnap = read_json(QUOTES, {}) or {}
        for c in qcodes:
            qq = live.get(c)
            if qq and qq.get("c"):
                qsnap[c] = {"code": c, "name": qq.get("nm") or codes[c]["n"], "price": int(qq["c"]),
                            "rate": qq.get("r", 0.0), "market_status": qq.get("st", ""), "exchange": ""}
        save_atomic(QUOTES, qsnap)
    except Exception as e:
        print("quotes 스냅숏 실패: %s" % e, file=sys.stderr)

    # ----- 차트 생성 (새 포착 상위 + 오늘 포착분 일부)
    if not args.no_charts:
        chart_items = list(sent_items) + list(held_items)
        if not chart_items:
            # 새 포착이 없어도 오늘의 상위 포착 종목 차트가 아직 없으면 만들어 둔다
            for day_key, lst in sorted(cands.items(), key=lambda kv: -max([x["score"] for x in kv[1]] or [0])):
                chart_items.extend(lst[:2])
        generate_charts(chart_items, today, max_charts=50)

    # ----- bars_base 가 아직 오래됐으면 다음 스캔을 위해 정리(위에서 이미 처리됨)
    payload = write_data_json(now)
    # ----- 모의(가상) 자동매매 — 켜짐 상태면 스캔 직후 1회 실행 (실제 주문 없음)
    try:
        if SCRIPT_DIR not in sys.path:
            sys.path.insert(0, SCRIPT_DIR)
        import paper_trade
        paper_trade.auto_run_from_payload(payload, now)
    except Exception as e:
        print("paper trade 자동 실행 실패: %s" % e, file=sys.stderr)
    print("새 포착 %d건 (발송 %d · 보류 %d) · 오늘 누적 %d건 · 후보 cm=%d bowl=%d riemann=%d pro=%d "
          "super_blue=%d super_conv=%d super_base=%d larry=%d new_month=%d turtle=%d ichimoku4=%d "
          "ichimoku_yang=%d riemann_sig1=%d · data.json signals=%d" % (
              len(pending), len(sent_items), len(held_items), payload["meta"]["today_count"],
              len(cands["cm"]), len(cands["bowl"]), len(cands["riemann"]), len(cands["pro"]),
              len(cands["super_blue"]), len(cands["super_conv"]), len(cands["super_base"]),
              len(cands["larry"]), len(cands["new_month"]), len(cands["turtle"]),
              len(cands["ichimoku4"]), len(cands["ichimoku_yang"]), len(cands["riemann_sig1"]),
              len(payload["signals"])))
    if sent_kinds_msg:
        print("텔레그램 발송 종류:", ", ".join(LABELS.get(k, k) for k in sent_kinds_msg))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except Exception as err:
        print("스캔 실패: %s" % err, file=sys.stderr)
        sys.exit(2)
