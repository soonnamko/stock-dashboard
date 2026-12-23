#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""13대 검색식(📡 13대 검색식 실시간 포착) 종목 차트 이미지 렌더러.

사용:
  python3 work-charts/render_chart.py --code 028260 --signal super_conv --out work-charts/sample_028260_super_conv.png
  python3 work-charts/render_chart.py --code 098460 --signal riemann --out work-charts/sample_098460_riemann.png --bars 150

- signal: cm | bowl | riemann | pro | super_blue | super_conv | super_base | larry | new_month | turtle | ichimoku4 | ichimoku_yang | riemann_sig1
- 데이터: scheduled-actions/📡-4대-검색식-실시간-포착/state/bars_base.json.gz + bars_delta.json
  (없는 종목이면 네이버 fchart 일봉으로 보충)
- 지표 공식은 같은 폴더 check.sh 구현과 동일하게 맞췄다.
"""
import argparse
import gzip
import json
import os
import sys
import urllib.request

import matplotlib

matplotlib.use("Agg")
import matplotlib.font_manager as fm
import matplotlib.patheffects as pe
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.lines import Line2D
from matplotlib.patches import Patch, Rectangle
from matplotlib.ticker import FuncFormatter

# ---------------------------------------------------------------- paths / style
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(SCRIPT_DIR)
# GitHub 패키지·집 노트북 모두에서 state/ 폴더를 그대로 읽는다
DEFAULT_STATE_DIR = os.environ.get("DASHBOARD_STATE_DIR", os.path.join(ROOT, "state"))

FONT_CANDIDATES = [
    "/usr/share/fonts/pickle-hwp/NotoSansCJKkr-Regular.ttf",
    "/usr/share/fonts/truetype/nanum/NanumGothic.ttf",
    "/usr/share/fonts/truetype/nanum/NanumGothicBold.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJKkr-Regular.otf",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    # Windows (집 노트북)
    "C:/Windows/Fonts/malgun.ttf",
    "C:/Windows/Fonts/malgunbd.ttf",
    "C:/Windows/Fonts/gulim.ttc",
    # macOS
    "/System/Library/Fonts/AppleSDGothicNeo.ttc",
]

BG = "#0b0e14"
GRID = "#3b4354"
SPINE = "#4b5563"
TEXT = "#e5e7eb"
MUTED = "#9ca3af"
UP = "#ef4444"      # 양봉 빨강
DOWN = "#3b82f6"    # 음봉 파랑
YELLOW = "#facc15"
ORANGE = "#fb923c"
RED = "#ef4444"
ROSE = "#f43f5e"
GREEN = "#22c55e"
PINK = "#ec4899"
CYAN = "#38bdf8"
PURPLE = "#c084fc"

SIGNALS = {
    "cm": "cm슬랭 구름위",
    "bowl": "밥그릇 3번자리",
    "riemann": "리만슈트맥스 먼저나옴",
    "pro": "PRO 이격도",
    "super_blue": "1- 슈퍼 파란신호",
    "super_conv": "2- 슈퍼 수렴신호",
    "super_base": "슈퍼트렌드바닥돌파",
    "larry": "래리윌리암스 월시초가 기준선",
    "new_month": "new월시초돌파",
    "turtle": "터틀신호",
    "ichimoku4": "일목 4선 상승·선행2 돌파",
    "ichimoku_yang": "일목 양운전환",
    "riemann_sig1": "리만 신호1_바닥변곡",
}

H_PC = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36",
    "Referer": "https://finance.naver.com/",
}
H_MOB = {
    "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15",
    "Referer": "https://m.stock.naver.com/",
}


def setup_font():
    chosen = None
    for f in FONT_CANDIDATES:
        if os.path.exists(f):
            try:
                fm.fontManager.addfont(f)
                chosen = fm.FontProperties(fname=f).get_name()
                break
            except Exception:
                continue
    if chosen:
        plt.rcParams["font.family"] = chosen
    plt.rcParams["axes.unicode_minus"] = False
    return chosen


# ---------------------------------------------------------------- data loading
def load_state(state_dir):
    base = None
    bp = os.path.join(state_dir, "bars_base.json.gz")
    if os.path.exists(bp):
        with gzip.open(bp, "rb") as f:
            base = json.loads(f.read().decode("utf-8"))
    delta = {}
    dp = os.path.join(state_dir, "bars_delta.json")
    if os.path.exists(dp):
        try:
            delta = json.loads(open(dp, encoding="utf-8").read()).get("dates") or {}
        except Exception:
            delta = {}
    return base, delta


def _fetch_fchart_rows(code, count):
    url = (
        "https://fchart.stock.naver.com/sise.nhn?symbol=%s&timeframe=day"
        "&count=%d&requestType=0" % (code, count)
    )
    try:
        req = urllib.request.Request(url, headers=H_PC)
        with urllib.request.urlopen(req, timeout=15) as r:
            txt = r.read().decode("euc-kr", "ignore")
        rows = []
        for m in txt.split('<item data="')[1:]:
            f = m.split('"')[0].split("|")
            if len(f) < 6:
                continue
            try:
                rows.append([f[0]] + [float(x) for x in f[1:6]])
            except ValueError:
                continue
        rows.sort(key=lambda r: r[0])
        return rows
    except Exception:
        return []


def _fetch_name(code):
    try:
        url = "https://m.stock.naver.com/api/stock/%s/basic" % code
        req = urllib.request.Request(url, headers=H_MOB)
        with urllib.request.urlopen(req, timeout=8) as r:
            js = json.loads(r.read().decode("utf-8", "ignore"))
        return js.get("stockName") or code
    except Exception:
        return code


def build_context(code, signal, state_dir, bars_wanted):
    base, delta = load_state(state_dir)
    rec = None
    base_date = None
    if base:
        rec = (base.get("codes") or {}).get(code)
        base_date = base.get("base_date")

    src = None
    if rec is not None:
        if signal == "bowl" and rec.get("d"):
            src = rec["d"]
        elif rec.get("d"):
            src = rec["d"]
        else:
            src = rec.get("p")

    rows = []
    if src:
        for r in src:
            if r and len(r) >= 6:
                rows.append([str(r[0]), float(r[1]), float(r[2]), float(r[3]), float(r[4]), float(r[5])])
    need_more = (not rows) or (signal == "bowl" and len(rows) < 460) or len(rows) < 60
    if need_more and base_date:
        got = _fetch_fchart_rows(code, 700 if signal == "bowl" else 320)
        if got and len(got) > len(rows):
            if not rows or got[-1][0] >= rows[-1][0]:
                rows = got
    if not rows and not base_date:
        rows = _fetch_fchart_rows(code, 700 if signal == "bowl" else 320)

    if not rows:
        raise SystemExit("종목 %s 데이터를 찾을 수 없습니다(state/base 없음, fchart 실패)." % code)

    # merge delta rows that are newer than what we have
    last_d = rows[-1][0]
    for dt in sorted(delta):
        if dt > last_d:
            r2 = (delta.get(dt) or {}).get(code)
            if r2 and len(r2) >= 5:
                rows.append([dt, float(r2[0]), float(r2[1]), float(r2[2]), float(r2[3]), float(r2[4])])
                last_d = dt

    rows.sort(key=lambda r: r[0])

    name = rec.get("n") if rec else None
    if not name:
        name = _fetch_name(code)
    market = rec.get("m") if rec else ""

    n = len(rows)
    bars = max(30, min(int(bars_wanted), n))
    start = n - bars

    ctx = dict(
        code=code,
        name=name,
        market=market,
        rec=rec,
        base_date=base_date or rows[-1][0],
        rows=rows,
        dates=[r[0] for r in rows],
        O=[r[1] for r in rows],
        H=[r[2] for r in rows],
        L=[r[3] for r in rows],
        C=[r[4] for r in rows],
        V=[r[5] for r in rows],
        n=n,
        bars=bars,
        start=start,
    )
    return ctx


# ---------------------------------------------------------------- math helpers
def ema_series(v, n):
    """check.sh의 ema_series와 동일: 첫 값 seed, alpha=2/(n+1)."""
    a = 2.0 / (n + 1.0)
    out = []
    e = v[0]
    for x in v:
        e = e + a * (x - e)
        out.append(e)
    return out


def ema_mean_seed(v, n):
    out = [None] * len(v)
    if len(v) < n:
        return out
    a = 2.0 / (n + 1.0)
    e = sum(v[:n]) / n
    out[n - 1] = e
    for i in range(n, len(v)):
        e = v[i] * a + e * (1.0 - a)
        out[i] = e
    return out


def ema_anchored(v, n, anchor_idx, anchor_val):
    """anchor_idx 시점의 값이 anchor_val이 되도록 앞/뒤로 이어 붙인 EMA (역산 포함)."""
    a = 2.0 / (n + 1.0)
    out = [None] * len(v)
    out[anchor_idx] = anchor_val
    for i in range(anchor_idx, 0, -1):
        out[i - 1] = (out[i] - a * v[i]) / (1.0 - a)
    for i in range(anchor_idx + 1, len(v)):
        out[i] = v[i] * a + out[i - 1] * (1.0 - a)
    return out


def sma(v, n):
    out = [None] * len(v)
    s = 0.0
    for i, x in enumerate(v):
        s += x
        if i >= n:
            s -= v[i - n]
        if i >= n - 1:
            out[i] = s / n
    return out


def fmt_date(d):
    return "%s-%s-%s" % (d[:4], d[4:6], d[6:8])


# ---------------------------------------------------------------- indicator calcs
def calc_cm(ctx):
    n, C, O, V = ctx["n"], ctx["C"], ctx["O"], ctx["V"]
    CM = [0.0] * n
    DM = [0.0] * n
    BAL = [0.0] * n
    JK = [0.0] * n
    for i in range(n):
        s = max(0, i - 19)
        up_c = []
        dn_c = []
        up_v = dn_v = tot_v = up_val = dn_val = 0.0
        for j in range(s, i + 1):
            if C[j] > O[j]:
                up_c.append(C[j])
                up_v += V[j]
                up_val += C[j] * V[j]
            elif C[j] < O[j]:
                dn_c.append(C[j])
                dn_v += V[j]
                dn_val += C[j] * V[j]
            tot_v += V[j]
        CM[i] = sum(up_c) / len(up_c) if up_c else C[s]
        DM[i] = sum(dn_c) / len(dn_c) if dn_c else C[s]
        BAL[i] = (up_v - dn_v) / tot_v * 100 if tot_v > 0 else 0.0
        JK[i] = up_val / (up_val + dn_val) * 100 if (up_val + dn_val) > 0 else 50.0
    jk6 = ema_series(JK, 6)
    sig = [False] * n
    for i in range(1, n):
        sig[i] = (
            C[i] > CM[i]
            and C[i - 1] <= CM[i - 1]
            and CM[i] > DM[i]
            and (BAL[i] > 0 or JK[i] > jk6[i])
        )
    return dict(CM=CM, DM=DM, BAL=BAL, JK=JK, jk6=jk6, sig=sig)


def calc_riemann(ctx):
    n, C, H = ctx["n"], ctx["C"], ctx["H"]
    e5 = ema_series(C, 5)
    e10 = ema_series(C, 10)
    e20 = ema_series(C, 20)
    e12 = ema_series(C, 12)
    e26 = ema_series(C, 26)
    e60 = ema_series(C, 60)

    up = dn = None
    y = [None] * n
    macd_cu = [False] * n
    macd_cd = [False] * n
    for i in range(n):
        m = e12[i] - e26[i]
        if i > 0:
            pm = e12[i - 1] - e26[i - 1]
            if pm <= 0 < m:
                up = e26[i]
                macd_cu[i] = True
            elif pm >= 0 > m:
                dn = e26[i]
                macd_cd[i] = True
        if up is not None:
            up = max(up, e26[i])
        if dn is not None:
            dn = min(dn, e26[i])
        if up is not None and dn is not None:
            y[i] = (up + dn) / 2

    cross_y = [False] * n
    sig = [False] * n
    last_cu = None
    metrics = dict(cy=None, conv=None, dd=None, days_cu=None, e5=None, e10=None, e20=None, e26=None, e60=None)
    for i in range(1, n):
        if y[i] is not None and y[i - 1] is not None and C[i] > y[i] and C[i - 1] <= y[i - 1]:
            cross_y[i] = True
        if macd_cu[i]:
            last_cu = i
        if y[i] is None:
            continue
        days_cu = (i - last_cu) if last_cu is not None else 999
        hi120 = max(H[max(0, i - 119):i + 1])
        dd = (C[i] / hi120 - 1) * 100
        cy = (C[i] / y[i] - 1) * 100
        mas = [e5[i], e10[i], e20[i], e26[i], e60[i]]
        conv = (max(mas) - min(mas)) / min(mas) * 100
        recent_cross = any(cross_y[j] for j in range(max(0, i - 2), i + 1))
        sig[i] = (
            dd <= -15
            and conv <= 8
            and e5[i] > e10[i] > e20[i]
            and days_cu <= 10
            and 0 < cy <= 10
            and recent_cross
        )
        if i == n - 1:
            metrics = dict(cy=cy, conv=conv, dd=dd, days_cu=days_cu,
                           e5=e5[i], e10=e10[i], e20=e20[i], e26=e26[i], e60=e60[i])
    return dict(e5=e5, e10=e10, e20=e20, e12=e12, e26=e26, e60=e60, y=y,
                macd_cu=macd_cu, macd_cd=macd_cd, cross_y=cross_y, sig=sig, metrics=metrics)


def calc_pro(ctx):
    n, C = ctx["n"], ctx["C"]
    e25 = ema_series(C, 25)
    D = [C[i] / e25[i] * 100.0 for i in range(n)]
    S1 = [0.0] * n
    S2 = [0.0] * n
    for i in range(n):
        w9 = D[max(0, i - 8):i + 1]
        w26 = D[max(0, i - 25):i + 1]
        w52 = D[max(0, i - 51):i + 1]
        S1[i] = (max(w9) + min(w9) + max(w26) + min(w26)) / 4.0
        S2[i] = (max(w52) + min(w52)) / 2.0
    th = [S1[i] - S2[i] for i in range(n)]
    pink = [t >= 0 for t in th]
    flip = [False] * n
    sig = [False] * n
    green_run = 0
    for i in range(n):
        if pink[i]:
            if i > 0 and not pink[i - 1]:
                flip[i] = True
                sig[i] = (0 <= th[i] <= 2.5 and green_run >= 10)
            green_run = 0
        else:
            if i > 0 and pink[i - 1]:
                flip[i] = True
            green_run += 1
            sig[i] = (-0.15 <= th[i] < 0 and green_run >= 10)
    # 마지막 봉 기준 초록 유지일(분홍이면 직전 초록 구간 길이)
    gr_last = 0
    j = n - 1
    if pink[-1]:
        j = n - 2
    while j >= 0 and not pink[j]:
        gr_last += 1
        j -= 1
    return dict(e25=e25, D=D, S1=S1, S2=S2, th=th, pink=pink, flip=flip, sig=sig, green_days=gr_last)


def calc_super_blue(ctx):
    n, C, O, H, L = ctx["n"], ctx["C"], ctx["O"], ctx["H"], ctx["L"]
    tr = [0.0] * n
    tr[0] = H[0] - L[0]
    for i in range(1, n):
        pc = C[i - 1]
        tr[i] = max(H[i] - L[i], abs(H[i] - pc), abs(L[i] - pc))
    atr = [0.0] * n
    a = 2.0 / 11.0
    atr[0] = tr[0]
    for i in range(1, n):
        atr[i] = atr[i - 1] + a * (tr[i] - atr[i - 1])
    up_b = [(H[i] + L[i]) / 2.0 + 3.0 * atr[i] for i in range(n)]
    dn_b = [(H[i] + L[i]) / 2.0 - 3.0 * atr[i] for i in range(n)]
    st = [None] * n
    for i in range(1, n):
        if C[i] > up_b[i - 1]:
            st[i] = dn_b[i]
        elif C[i] < dn_b[i - 1]:
            st[i] = up_b[i]
        else:
            st[i] = dn_b[i]
    e20 = ema_series(C, 20)
    tsf = [None] * n
    xb = 6.5
    den = sum((x - xb) ** 2 for x in range(14))
    for i in range(13, n):
        w = C[i - 13:i + 1]
        yb = sum(w) / 14.0
        sl = sum((x - xb) * (w[int(x)] - yb) for x in range(14)) / den
        tsf[i] = yb + sl * (13 - xb)
    sig = [False] * n
    for i in range(1, n):
        if tsf[i] is None or st[i - 1] is None:
            continue
        sig[i] = (
            C[i - 1] <= st[i - 1]
            and C[i] > st[i]
            and C[i - 1] <= e20[i - 1]
            and C[i] > e20[i]
            and C[i] > tsf[i]
            and C[i] > O[i]
        )
    return dict(atr=atr, up_b=up_b, dn_b=dn_b, st=st, e20=e20, tsf=tsf, sig=sig)


def calc_super_conv(ctx):
    n, C = ctx["n"], ctx["C"]
    e12 = ema_series(C, 12)
    e26 = ema_series(C, 26)
    e20 = ema_series(C, 20)
    mcd = [e12[i] - e26[i] for i in range(n)]
    m1 = [None] * n
    m2 = [None] * n
    cu1 = [False] * n
    cu2 = [False] * n
    cnd = [False] * n
    _hi = _lo = None
    for i in range(n):
        if i >= 1:
            if mcd[i - 1] <= 0 < mcd[i]:
                _hi = e20[i]
            elif _hi is not None:
                _hi = max(_hi, e20[i])
            if mcd[i - 1] >= 0 > mcd[i]:
                _lo = e20[i]
            elif _lo is not None:
                _lo = min(_lo, e20[i])
        m1[i] = _hi
        m2[i] = _lo
        if i >= 1:
            if _hi is not None and m1[i - 1] is not None and C[i] > m1[i] and C[i - 1] <= m1[i - 1]:
                cu1[i] = True
            if _lo is not None and m2[i - 1] is not None and C[i] > m2[i] and C[i - 1] <= m2[i - 1]:
                cu2[i] = True
            cnd[i] = bool(cu1[i] or (cu2[i] and e20[i] > e20[i - 1]))
    ub = [None] * n
    last_c = None
    last_idx = None
    for i in range(n):
        if cnd[i]:
            last_c = C[i]
            last_idx = i
        ub[i] = last_c
    sig = [False] * n
    for i in range(1, n):
        sig[i] = (
            ub[i] is not None and ub[i - 1] is not None
            and C[i] > ub[i] and C[i - 1] <= ub[i - 1]
        )
    return dict(e12=e12, e26=e26, e20=e20, mcd=mcd, m1=m1, m2=m2, cu1=cu1, cu2=cu2,
                cnd=cnd, ub=ub, sig=sig, last_cond=last_idx)


def calc_super_base(ctx):
    """슈퍼트렌드바닥돌파 (check.sh ⑦과 동일).
    M=Macd(12,26), M26=EMA(C,26), 바닥선=LowestSince(1,CrossDown(M,0),M26)
    EMA5~8 중 하나 이상 당일 바닥선 상향 돌파 + C>CM + M[0]>M[1]>M[2]
    + (V>=20일 평균×1.2 또는 당일 거래대금>=30억)
    """
    n, C, O, V = ctx["n"], ctx["C"], ctx["O"], ctx["V"]
    e5 = ema_series(C, 5)
    e6 = ema_series(C, 6)
    e7 = ema_series(C, 7)
    e8 = ema_series(C, 8)
    e12 = ema_series(C, 12)
    e26 = ema_series(C, 26)
    mcd = [e12[i] - e26[i] for i in range(n)]
    base = [None] * n
    crossdown = [False] * n
    cur = None
    for i in range(1, n):
        if mcd[i - 1] > 0 and mcd[i] <= 0:
            cur = e26[i]
            crossdown[i] = True
        elif cur is not None:
            cur = min(cur, e26[i])
        base[i] = cur

    CM = [0.0] * n
    DM = [0.0] * n
    for i in range(n):
        s = max(0, i - 19)
        up = [C[j] for j in range(s, i + 1) if C[j] > O[j]]
        dn = [C[j] for j in range(s, i + 1) if C[j] < O[j]]
        CM[i] = sum(up) / len(up) if up else C[s]
        DM[i] = sum(dn) / len(dn) if dn else C[s]

    hit_emas = [None] * n
    brk = [False] * n
    sig = [False] * n
    for i in range(2, n):
        if base[i] is None or base[i - 1] is None:
            continue
        km = [k for k, ee in ((5, e5), (6, e6), (7, e7), (8, e8))
              if ee[i - 1] <= base[i - 1] and ee[i] > base[i]]
        hit_emas[i] = km
        if not km:
            continue
        brk[i] = True
        vol20 = sum(V[i - 20:i]) / 20.0 if i >= 20 else 0.0
        vol_ok = (vol20 > 0 and V[i] >= vol20 * 1.2) or (C[i] * V[i] / 1e8 >= 30.0)
        sig[i] = bool(C[i] > CM[i] and mcd[i] > mcd[i - 1] > mcd[i - 2] and vol_ok)

    vol20_last = sum(V[-21:-1]) / 20.0 if n >= 21 else 0.0
    metrics = dict(
        base=base[-1],
        base_prev=base[-2] if n >= 2 else None,
        hit=hit_emas[-1] or [],
        cm=CM[-1], dm=DM[-1],
        mcd3=(mcd[-3] if n >= 3 else None, mcd[-2] if n >= 2 else None, mcd[-1]),
        vol20=vol20_last,
        vratio=(V[-1] / vol20_last) if vol20_last > 0 else None,
        val=C[-1] * V[-1] / 1e8,
        last_sig=next((i for i in range(n - 1, -1, -1) if sig[i]), None),
    )
    return dict(e5=e5, e6=e6, e7=e7, e8=e8, e12=e12, e26=e26, mcd=mcd, base=base,
                crossdown=crossdown, CM=CM, DM=DM, hit_emas=hit_emas, brk=brk, sig=sig,
                metrics=metrics)


def calc_bowl(ctx):
    n = ctx["n"]
    C, O, H, L, V = ctx["C"], ctx["O"], ctx["H"], ctx["L"], ctx["V"]
    rec = ctx.get("rec") or {}
    snap = rec.get("e") or {}
    base_date = ctx.get("base_date")

    anchor_idx = None
    for i in range(n - 1, -1, -1):
        if ctx["dates"][i] <= base_date:
            anchor_idx = i
            break

    E = {}
    for nn in (5, 15, 33, 56, 112, 168, 224, 448):
        sv = snap.get(str(nn)) if isinstance(snap, dict) else None
        if sv is not None and anchor_idx is not None and anchor_idx >= 0:
            E[nn] = ema_anchored(C, nn, anchor_idx, float(sv))
        else:
            E[nn] = ema_mean_seed(C, nn)
    SMA = {k: sma(C, k) for k in (20, 60, 120, 240)}

    spanA = [None] * n  # 선행스팬1 (i+26에 표시)
    spanB = [None] * n  # 선행스팬2
    conv9 = [None] * n
    base26 = [None] * n
    hh52 = [None] * n
    ll52 = [None] * n
    for i in range(n):
        h9 = max(H[max(0, i - 8):i + 1])
        l9 = min(L[max(0, i - 8):i + 1])
        h26 = max(H[max(0, i - 25):i + 1])
        l26 = min(L[max(0, i - 25):i + 1])
        h52 = max(H[max(0, i - 51):i + 1])
        l52 = min(L[max(0, i - 51):i + 1])
        conv9[i] = (h9 + l9) / 2.0
        base26[i] = (h26 + l26) / 2.0
        hh52[i] = h52
        ll52[i] = l52
        spanA[i] = (conv9[i] + base26[i]) / 2.0
        spanB[i] = (h52 + l52) / 2.0

    # 5/15 정배열 경과 봉
    d515 = [None] * n
    run = 0
    for i in range(n):
        if E[5][i] is not None and E[15][i] is not None and E[5][i] > E[15][i]:
            run += 1
            d515[i] = run - 1
        else:
            run = 0

    # 168/224 상향 돌파 횟수(최근 120봉)
    cross168 = [False] * n
    cross224 = [False] * n
    for i in range(1, n):
        if E[168][i] is not None and E[168][i - 1] is not None and C[i] > E[168][i] and C[i - 1] <= E[168][i - 1]:
            cross168[i] = True
        if E[224][i] is not None and E[224][i - 1] is not None and C[i] > E[224][i] and C[i - 1] <= E[224][i - 1]:
            cross224[i] = True

    types_at = [[] for _ in range(n)]
    detail = [None] * n
    for i in range(26, n):
        sA = spanA[i - 26]
        sB = spanB[i - 26]
        top = max(sA, sB)
        bot = min(sA, sB)
        cur_thick = (top - bot) / C[i] * 100.0
        fwd_thick = abs(spanA[i] - spanB[i]) / C[i] * 100.0
        ma20 = sum(C[max(0, i - 19):i + 1]) / min(20, i + 1)
        common = (
            cur_thick <= 10
            and fwd_thick <= 4
            and C[i] > top
            and C[i] > sB
            and conv9[i] >= base26[i] * 0.985
            and C[i] > ma20
        )
        hi400 = max(H[max(0, i - 399):i + 1])
        lo400 = min(L[max(0, i - 399):i + 1])
        impulse = lo400 > 0 and (hi400 / lo400) >= 1.5
        hi300 = max(H[max(0, i - 299):i + 1])
        lo300 = min(L[max(0, i - 299):i + 1])
        dd300 = (C[i] / hi300 - 1) * 100.0
        up_low = (C[i] / lo300 - 1) * 100.0 if lo300 > 0 else 0.0
        hi60 = max(H[max(0, i - 59):i + 1])
        short_align = E[5][i] > E[15][i] > E[33][i]
        cnt168 = sum(1 for j in range(max(1, i - 119), i + 1) if cross168[j])
        cnt224 = sum(1 for j in range(max(1, i - 119), i + 1) if cross224[j])
        prev20 = list(range(max(0, i - 20), i))
        val20 = (sum(C[j] * V[j] for j in prev20) / max(1, len(prev20)) / 1e8) if prev20 else 0.0
        val_today = C[i] * V[i] / 1e8

        if (
            common and impulse
            and dd300 <= -30 and up_low >= 5
            and E[448][i] > E[224][i] > E[168][i] > E[112][i] > E[56][i]
            and (E[448][i] - E[56][i]) / E[448][i] * 100 <= 15
            and 0.90 <= C[i] / E[224][i] <= 1.15
            and (cnt168 + cnt224) >= 2
            and short_align and d515[i] is not None and d515[i] <= 40
            and conv9[i] > conv9[i - 1]
        ):
            types_at[i].append("A")
        if (
            common and impulse
            and (C[i] / hi60 - 1) >= -12
            and C[i] > E[168][i] and C[i] > E[224][i]
            and short_align and val20 > 0 and val_today >= val20 * 1.5
        ):
            types_at[i].append("B")
        if (
            val20 > 0 and val_today >= val20 * 3 and val_today >= 50
            and C[i] > E[168][i] and C[i] > top and C[i] > conv9[i]
            and dd300 <= -8 and (C[i] / hi60 - 1) >= -10
        ):
            types_at[i].append("C")
        detail[i] = dict(cur_thick=cur_thick, fwd_thick=fwd_thick, vs224=(C[i] / E[224][i] - 1) * 100,
                         dd300=dd300, top=top, bot=bot, conv9=conv9[i], base26=base26[i],
                         val_today=val_today, val20=val20)

    return dict(E=E, SMA=SMA, spanA=spanA, spanB=spanB, conv9=conv9, base26=base26,
                hh52=hh52, ll52=ll52, types_at=types_at, detail=detail, d515=d515)


# ---------------------------------------------------------------- chart helpers
def make_fig(height=8.8):
    return plt.figure(figsize=(14.4, height), dpi=120, facecolor=BG)


def add_title(fig, ctx, signal):
    title = "%s(%s) · %s (%s)" % (ctx["name"], ctx["code"], SIGNALS[signal], fmt_date(ctx["dates"][-1]))
    t = fig.text(0.5, 0.971, title, ha="center", va="center", fontsize=18.5, color="#f8fafc",
                 zorder=30)
    t.set_path_effects([pe.withStroke(linewidth=0.7, foreground="#f8fafc")])
    sub = "%s · 일봉 %d봉 표시 (기준봉 %s)" % (
        (ctx.get("market") or "KRX"), ctx["bars"], fmt_date(ctx["dates"][-1]))
    fig.text(0.5, 0.940, sub, ha="center", va="center", fontsize=9.0, color="#6b7280", zorder=30)
    return title


def add_legend(fig, handles, ncol, y=0.922):
    return fig.legend(handles=handles, loc="upper center", bbox_to_anchor=(0.5, y), ncol=ncol,
                      frameon=False, fontsize=9.0, handlelength=1.9, columnspacing=1.25,
                      handletextpad=0.5, labelcolor="#cbd5e1", borderaxespad=0.0)


def style_axes(ax, xlim, ylim, show_xticks=True):
    ax.set_facecolor(BG)
    ax.set_xlim(*xlim)
    ax.set_ylim(*ylim)
    ax.grid(True, color=GRID, alpha=0.25, linewidth=0.7)
    ax.set_axisbelow(True)
    for s in ax.spines.values():
        s.set_color(SPINE)
        s.set_linewidth(0.8)
    ax.tick_params(axis="both", colors=MUTED, labelsize=8.5, length=3, width=0.8)
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, p: "{:,.0f}".format(v)))
    if not show_xticks:
        ax.tick_params(axis="x", labelbottom=False)


def set_x_ticks(ax, ctx, step=20):
    m = ctx["bars"]
    start = ctx["start"]
    ticks = list(range(0, m, step))
    labels = []
    for t in ticks:
        d = ctx["dates"][start + t]
        labels.append("%d\n%s-%s" % (t, d[4:6], d[6:8]))
    ax.set_xticks(ticks)
    ax.set_xticklabels(labels, fontsize=8.0, color=MUTED)


def draw_candles(ax, x, O, H, L, C, yr):
    min_body = yr * 0.0012
    w = 0.66
    for i in range(len(x)):
        up = C[i] >= O[i]
        col = UP if up else DOWN
        ax.vlines(x[i], L[i], H[i], color=col, linewidth=1.1, zorder=2)
        lo = min(O[i], C[i])
        hi = max(O[i], C[i])
        if hi - lo < min_body:
            hi = lo + min_body
        ax.add_patch(Rectangle((x[i] - w / 2.0, lo), w, hi - lo, facecolor=col, edgecolor=col,
                               linewidth=0.5, zorder=3))


def draw_arrow(ax, x, y, color, size=78, zorder=8, edge="#0b0e14"):
    ax.scatter([x], [y], marker="^", s=size, c=color, edgecolors=edge, linewidths=0.7, zorder=zorder)


def draw_price_guides(ax, close, prev_close, yspan):
    ax.axhline(close, color="#f8fafc", linestyle=(0, (6, 3)), linewidth=1.0, alpha=0.9, zorder=4)
    tags = [("현재 %s" % format(close, ",.0f"), close, "#f8fafc", "#0b0e14", 0)]
    if prev_close and abs(prev_close - close) > 1e-9:
        ax.axhline(prev_close, color="#94a3b8", linestyle=(0, (2, 3)), linewidth=0.95, alpha=0.8, zorder=4)
        dy = 0
        if abs(close - prev_close) < 0.04 * yspan:
            dy = -15 if close >= prev_close else 15
        tags.append(("전일 %s" % format(prev_close, ",.0f"), prev_close, "#94a3b8", "#0b0e14", dy))
    for text, y, bg, fg, dy in tags:
        ax.annotate(text, xy=(1.0, y), xycoords=("axes fraction", "data"), xytext=(6, dy),
                    textcoords="offset points", va="center", ha="left", fontsize=8.4, color=fg,
                    bbox=dict(boxstyle="round,pad=0.28", fc=bg, ec="none"),
                    annotation_clip=False, zorder=20)


def add_footer(fig, text, x=0.048, y=0.016):
    fig.text(x, y, text, ha="left", va="bottom", fontsize=8.9, color="#9ca3af", linespacing=1.55)


def step_xy(x, y):
    """None 구간을 건너뛰며 계단선 좌표를 만든다."""
    xs = []
    ys = []
    prev = None
    for i, v in enumerate(y):
        if v is None:
            continue
        if prev is None:
            xs.append(x[i])
            ys.append(v)
        else:
            xs.append(x[i])
            ys.append(prev)
            xs.append(x[i])
            ys.append(v)
        prev = v
    if prev is not None:
        xs.append(x[-1])
        ys.append(prev)
    return xs, ys


def sig_marker_indices(flags):
    return [i for i, f in enumerate(flags) if f]


def arrow_y(L, yr, pad_frac=0.018):
    return [L[i] - yr * pad_frac for i in range(len(L))]


def chg_pct(ctx):
    C = ctx["C"]
    if len(C) < 2 or not C[-2]:
        return 0.0
    return (C[-1] / C[-2] - 1.0) * 100.0


def legend_line(label, color, ls="-", lw=1.8, marker=None):
    return Line2D([0], [0], color=color, linestyle=ls, linewidth=lw, label=label,
                  marker=marker, markersize=7, markerfacecolor=color, markeredgecolor="#0b0e14")


# ---------------------------------------------------------------- renderers
def render_cm(ctx, ind, out_path, args):
    n, bars, start = ctx["n"], ctx["bars"], ctx["start"]
    x = np.arange(bars)
    O, H, L, C = ctx["O"][start:], ctx["H"][start:], ctx["L"][start:], ctx["C"][start:]
    CM = np.array(ind["CM"][start:])
    DM = np.array(ind["DM"][start:])
    yr = max(H) - min(L)

    vals = list(H) + list(L) + list(CM) + list(DM)
    y_lo = min(vals) - yr * 0.10
    y_hi = max(vals) + yr * 0.06

    fig = make_fig()
    ax = fig.add_axes([0.058, 0.135, 0.795, 0.735])
    style_axes(ax, (-0.8, bars - 0.2), (y_lo, y_hi))
    set_x_ticks(ax, ctx)

    ax.fill_between(x, DM, CM, color="#eab308", alpha=0.15, zorder=1)
    ax.plot(x, CM, color=YELLOW, linewidth=2.1, zorder=5, label="CM")
    ax.plot(x, DM, color=ORANGE, linewidth=1.9, zorder=5, label="DM")
    draw_candles(ax, x, O, H, L, C, yr)

    sig = ind["sig"][start:]
    idx = sig_marker_indices(sig)
    ay = arrow_y(L, yr)
    for k, i in enumerate(idx):
        is_last = (k == len(idx) - 1)
        draw_arrow(ax, x[i], ay[i] * 0 + min(L[i], DM[i], CM[i]) - yr * 0.028,
                   RED if is_last else YELLOW, size=170 if is_last else 72)

    draw_price_guides(ax, C[-1], ctx["C"][-2] if n >= 2 else None, yr)

    add_title(fig, ctx, "cm")
    add_legend(fig, [
        legend_line("CM (양봉 20봉 종가평균)", YELLOW, lw=2.1),
        legend_line("DM (음봉 20봉 종가평균)", ORANGE, lw=1.9),
        Patch(facecolor="#eab308", alpha=0.25, label="CM~DM 구름대"),
        legend_line("돌파 신호 ▲", YELLOW, ls="None", marker="^", lw=0),
        legend_line("최근 신호 ▲", RED, ls="None", marker="^", lw=0),
    ], ncol=5)

    d = ind
    foot = ("종가 %s (%+.2f%%) · CM %s / DM %s · 밸런스 %+.1f%% · 장악도 %.1f vs 붕괴 %.2f · 당일 거래대금 %.0f억"
            % (format(C[-1], ",.0f"), chg_pct(ctx), format(d["CM"][-1], ",.1f"), format(d["DM"][-1], ",.1f"),
               d["BAL"][-1], d["JK"][-1], d["jk6"][-1], C[-1] * ctx["V"][-1] / 1e8))
    if idx:
        foot += "\n최근 cm돌파 신호: %s (%s) · 오늘 신호 %s" % (
            fmt_date(ctx["dates"][start + idx[-1]]),
            "발생" if sig[-1] else "없음 — 전일 이전",
            "▲" if sig[-1] else "없음")
    add_footer(fig, foot)
    fig.savefig(out_path, facecolor=BG, bbox_inches=None)
    plt.close(fig)


def render_riemann(ctx, ind, out_path, args):
    n, bars, start = ctx["n"], ctx["bars"], ctx["start"]
    x = np.arange(bars)
    O, H, L, C = ctx["O"][start:], ctx["H"][start:], ctx["L"][start:], ctx["C"][start:]
    y = ind["y"][start:]
    yr = max(H) - min(L)

    vals = list(H) + list(L) + [v for v in y if v is not None]
    for k in ("e5", "e10", "e20", "e60"):
        vals += ind[k][start:]
    y_lo = min(vals) - yr * 0.10
    y_hi = max(vals) + yr * 0.06

    fig = make_fig()
    ax = fig.add_axes([0.058, 0.135, 0.795, 0.735])
    style_axes(ax, (-0.8, bars - 0.2), (y_lo, y_hi))
    set_x_ticks(ax, ctx)

    for k, col, lw in (("e5", "#f472b6", 1.0), ("e10", "#a78bfa", 1.0), ("e20", GREEN, 1.1), ("e60", "#60a5fa", 1.1)):
        ax.plot(x, ind[k][start:], color=col, linewidth=lw, alpha=0.75, zorder=4)
    ax.plot(x, ind["e26"][start:], color=ORANGE, linewidth=2.0, zorder=5)

    yx, yy = step_xy(x, y)
    ax.plot(yx, yy, color=YELLOW, linewidth=2.5, zorder=6)

    draw_candles(ax, x, O, H, L, C, yr)

    cy = ind["cross_y"][start:]
    idx = sig_marker_indices(cy)
    for k, i in enumerate(idx):
        is_last = (k == len(idx) - 1)
        draw_arrow(ax, x[i], L[i] - yr * 0.028, RED if is_last else YELLOW,
                   size=180 if is_last else 76)

    draw_price_guides(ax, C[-1], ctx["C"][-2] if n >= 2 else None, yr)

    add_title(fig, ctx, "riemann")
    add_legend(fig, [
        legend_line("노란 계단선 (상단+하단)/2", YELLOW, lw=2.5),
        legend_line("EMA26", ORANGE, lw=2.0),
        legend_line("EMA5", "#f472b6", lw=1.2),
        legend_line("EMA10", "#a78bfa", lw=1.2),
        legend_line("EMA20", GREEN, lw=1.2),
        legend_line("EMA60", "#60a5fa", lw=1.2),
        legend_line("종가 상향 돌파 ▲", YELLOW, ls="None", marker="^", lw=0),
        legend_line("최근 신호 ▲", RED, ls="None", marker="^", lw=0),
    ], ncol=8)

    mt = ind["metrics"]
    foot = ("종가 %s (%+.2f%%) · 노란선 %s 대비 %+.1f%% · EMA5~60 수렴 %.1f%% · 120일 고점 대비 %+.1f%% · MACD(12,26) 골든크로스 %d일 경과 · EMA5>10>20 %s"
            % (format(C[-1], ",.0f"), chg_pct(ctx), format(y[-1], ",.0f") if y[-1] is not None else "-",
               mt["cy"] or 0.0, mt["conv"] or 0.0, mt["dd"] or 0.0,
               mt["days_cu"] if mt["days_cu"] is not None else -1,
               "✓" if (ind["e5"][-1] > ind["e10"][-1] > ind["e20"][-1]) else "✕"))
    if idx:
        foot += "\n최근 종가↗노란선 돌파: %s (%s) · 오늘 신호 %s" % (
            fmt_date(ctx["dates"][start + idx[-1]]),
            "발생" if cy[-1] else "없음 — 이전 봉",
            "▲" if cy[-1] else "없음")
    add_footer(fig, foot)
    fig.savefig(out_path, facecolor=BG, bbox_inches=None)
    plt.close(fig)


def render_pro(ctx, ind, out_path, args):
    n, bars, start = ctx["n"], ctx["bars"], ctx["start"]
    x = np.arange(bars)
    O, H, L, C = ctx["O"][start:], ctx["H"][start:], ctx["L"][start:], ctx["C"][start:]
    e25 = ind["e25"][start:]
    S1 = ind["S1"][start:]
    S2 = ind["S2"][start:]
    th = ind["th"][start:]
    pink = ind["pink"][start:]
    flip = ind["flip"][start:]
    sig = ind["sig"][start:]
    yr = max(H) - min(L)

    vals = list(H) + list(L)
    y_lo = min(vals) - yr * 0.10
    y_hi = max(vals) + yr * 0.06

    fig = make_fig(9.2)
    ax = fig.add_axes([0.058, 0.395, 0.795, 0.475])
    ax2 = fig.add_axes([0.058, 0.135, 0.795, 0.215], sharex=ax)

    style_axes(ax, (-0.8, bars - 0.2), (y_lo, y_hi))
    style_axes(ax2, (-0.8, bars - 0.2),
               (float(np.min(np.minimum(S1, S2))) - (float(np.max(np.maximum(S1, S2))) - float(np.min(np.minimum(S1, S2)))) * 0.14,
                float(np.max(np.maximum(S1, S2))) + (float(np.max(np.maximum(S1, S2))) - float(np.min(np.minimum(S1, S2)))) * 0.06))
    ax.tick_params(axis="x", labelbottom=False)
    set_x_ticks(ax2, ctx)

    # top: candles + EMA25
    ax.plot(x, e25, color=ORANGE, linewidth=2.0, zorder=5)
    draw_candles(ax, x, O, H, L, C, yr)
    idx = sig_marker_indices(sig)
    for k, i in enumerate(idx):
        is_last = (k == len(idx) - 1)
        draw_arrow(ax, x[i], L[i] - yr * 0.028, RED if is_last else ROSE, size=170 if is_last else 76)
    draw_price_guides(ax, C[-1], ctx["C"][-2] if n >= 2 else None, yr)

    # bottom: PRO 이격도 cloud
    S1a = np.array(S1)
    S2a = np.array(S2)
    p_bool = np.array(pink, dtype=bool)
    ax2.fill_between(x, S1a, S2a, where=~p_bool, color=GREEN, alpha=0.30, interpolate=True, zorder=1)
    ax2.fill_between(x, S1a, S2a, where=p_bool, color=PINK, alpha=0.32, interpolate=True, zorder=1)
    ax2.plot(x, S1a, color="#f8fafc", linewidth=1.3, zorder=5)
    ax2.plot(x, S2a, color=YELLOW, linewidth=1.3, zorder=5)
    ax2.axhline(float(np.mean(S1a)), color=GRID, linewidth=0.6, alpha=0.5, zorder=0)

    ymin2 = float(np.min(np.minimum(S1a, S2a)))
    ymax2 = float(np.max(np.maximum(S1a, S2a)))
    span2 = ymax2 - ymin2
    fidx = sig_marker_indices(flip)
    for k, i in enumerate(fidx):
        is_last = (k == len(fidx) - 1)
        low_here = min(S1a[i], S2a[i]) - span2 * 0.10
        draw_arrow(ax2, x[i], low_here, RED if is_last else (PINK if pink[i] else GREEN),
                   size=130 if is_last else 64)

    ax2.text(0.0, 1.03, "PRO 이격도  선행1(흰 선) / 선행2(노란 선) · 초록 채움 = 선행1 < 선행2, 분홍 채움 = 선행1 ≥ 선행2",
             transform=ax2.transAxes, fontsize=8.2, color=MUTED, va="bottom", ha="left")

    # sharex hide ax x labels only; draw tick labels on ax2
    add_title(fig, ctx, "pro")
    add_legend(fig, [
        legend_line("EMA25 (이격도 기준선)", ORANGE, lw=2.0),
        legend_line("선행1", "#f8fafc", lw=1.3),
        legend_line("선행2", YELLOW, lw=1.3),
        Patch(facecolor=GREEN, alpha=0.4, label="선행1 < 선행2 (초록)"),
        Patch(facecolor=PINK, alpha=0.4, label="선행1 ≥ 선행2 (분홍)"),
        legend_line("전환 자리 ▲", PINK, ls="None", marker="^", lw=0),
        legend_line("최근 전환 ▲", RED, ls="None", marker="^", lw=0),
    ], ncol=7, y=0.928)

    foot = ("종가 %s (%+.2f%%) · D %.2f · 선행1 %.2f / 선행2 %.2f · 두께 %+.2f (%s%s) · 초록 구간 %d거래일"
            % (format(C[-1], ",.0f"), chg_pct(ctx), ind["D"][-1], ind["S1"][-1], ind["S2"][-1], ind["th"][-1],
               "분홍" if ind["pink"][-1] else "초록",
               " · 오늘 전환" if flip[-1] else "",
               ind["green_days"]))
    if fidx:
        foot += "\n최근 전환: %s (%s → %s) · 오늘 전환 %s" % (
            fmt_date(ctx["dates"][start + fidx[-1]]),
            "초록" if not pink[fidx[-1]] else "분홍",
            "분홍" if pink[fidx[-1]] else "초록",
            "▲" if flip[-1] else "없음")
    add_footer(fig, foot)
    fig.savefig(out_path, facecolor=BG, bbox_inches=None)
    plt.close(fig)


def render_super_blue(ctx, ind, out_path, args):
    n, bars, start = ctx["n"], ctx["bars"], ctx["start"]
    x = np.arange(bars)
    O, H, L, C = ctx["O"][start:], ctx["H"][start:], ctx["L"][start:], ctx["C"][start:]
    st = ind["st"][start:]
    e20 = ind["e20"][start:]
    up_b = ind["up_b"][start:]
    dn_b = ind["dn_b"][start:]
    tsf = ind["tsf"][start:]
    yr = max(H) - min(L)

    vals = list(H) + list(L) + list(up_b) + list(dn_b) + list(e20)
    vals += [v for v in tsf if v is not None]
    y_lo = min(vals) - yr * 0.10
    y_hi = max(vals) + yr * 0.06

    fig = make_fig()
    ax = fig.add_axes([0.058, 0.135, 0.795, 0.735])
    style_axes(ax, (-0.8, bars - 0.2), (y_lo, y_hi))
    set_x_ticks(ax, ctx)

    ax.fill_between(x, dn_b, up_b, color="#60a5fa", alpha=0.07, zorder=1)
    ax.plot(x, up_b, color="#93c5fd", linewidth=1.0, linestyle=(0, (4, 3)), alpha=0.8, zorder=4)
    ax.plot(x, dn_b, color="#fca5a5", linewidth=1.0, linestyle=(0, (4, 3)), alpha=0.8, zorder=4)
    ax.plot(x, e20, color=YELLOW, linewidth=1.7, zorder=5)

    stx = [x[i] for i in range(bars) if st[i] is not None]
    sty = [st[i] for i in range(bars) if st[i] is not None]
    if stx:
        ax.plot(stx, sty, color=CYAN, linewidth=2.4, zorder=6)
    # 최근 14봉 TSF 회귀선
    tsfx = [x[i] for i in range(bars) if tsf[i] is not None]
    tsy = [tsf[i] for i in range(bars) if tsf[i] is not None]
    if tsfx:
        ax.plot(tsfx[-14:], tsy[-14:], color=PURPLE, linewidth=1.4, linestyle=(0, (5, 2)), zorder=6)
        ax.scatter([tsfx[-1]], [tsy[-1]], s=26, color=PURPLE, zorder=7)

    draw_candles(ax, x, O, H, L, C, yr)

    sig = ind["sig"][start:]
    idx = sig_marker_indices(sig)
    for k, i in enumerate(idx):
        is_last = (k == len(idx) - 1)
        draw_arrow(ax, x[i], L[i] - yr * 0.028, RED if is_last else CYAN, size=180 if is_last else 80)

    draw_price_guides(ax, C[-1], ctx["C"][-2] if n >= 2 else None, yr)

    add_title(fig, ctx, "super_blue")
    add_legend(fig, [
        legend_line("ST (슈퍼트렌드)", CYAN, lw=2.4),
        legend_line("EMA20", YELLOW, lw=1.7),
        legend_line("상단밴드 / 하단밴드 (±3 ATR)", "#93c5fd", lw=1.0, ls=(0, (4, 3))),
        legend_line("TSF (14봉 선형회귀)", PURPLE, lw=1.4, ls=(0, (5, 2))),
        legend_line("파란신호 ▲", CYAN, ls="None", marker="^", lw=0),
        legend_line("최근 신호 ▲", RED, ls="None", marker="^", lw=0),
    ], ncol=6)

    foot = ("종가 %s (%+.2f%%) · ST %s · EMA20 %s · TSF %s · 상단밴드 %s / 하단밴드 %s · ATR(10) %s"
            % (format(C[-1], ",.0f"), chg_pct(ctx),
               format(st[-1], ",.1f") if st[-1] is not None else "-",
               format(e20[-1], ",.1f"),
               format(tsf[-1], ",.1f") if tsf[-1] is not None else "-",
               format(up_b[-1], ",.1f"), format(dn_b[-1], ",.1f"), format(ind["atr"][-1], ",.1f")))
    if idx:
        foot += "\n최근 파란신호: %s (%s)" % (fmt_date(ctx["dates"][start + idx[-1]]),
                                           "오늘 신호 ▲" if sig[-1] else "이전 봉")
    else:
        foot += "\n최근 150봉 내 파란신호 없음"
    add_footer(fig, foot)
    fig.savefig(out_path, facecolor=BG, bbox_inches=None)
    plt.close(fig)


def render_super_conv(ctx, ind, out_path, args):
    n, bars, start = ctx["n"], ctx["bars"], ctx["start"]
    x = np.arange(bars)
    O, H, L, C = ctx["O"][start:], ctx["H"][start:], ctx["L"][start:], ctx["C"][start:]
    m1 = ind["m1"][start:]
    m2 = ind["m2"][start:]
    ub = ind["ub"][start:]
    e20 = ind["e20"][start:]
    cnd = ind["cnd"][start:]
    sig = ind["sig"][start:]
    yr = max(H) - min(L)

    vals = list(H) + list(L) + list(e20)
    vals += [v for v in m1 if v is not None] + [v for v in m2 if v is not None] + [v for v in ub if v is not None]
    y_lo = min(vals) - yr * 0.10
    y_hi = max(vals) + yr * 0.06

    fig = make_fig()
    ax = fig.add_axes([0.058, 0.135, 0.795, 0.735])
    style_axes(ax, (-0.8, bars - 0.2), (y_lo, y_hi))
    set_x_ticks(ax, ctx)

    ax.plot(x, e20, color=YELLOW, linewidth=1.5, alpha=0.9, zorder=4)
    m1x = [x[i] for i in range(bars) if m1[i] is not None]
    m1y = [m1[i] for i in range(bars) if m1[i] is not None]
    if m1x:
        ax.plot(m1x, m1y, color=ORANGE, linewidth=1.7, zorder=5)
    m2x = [x[i] for i in range(bars) if m2[i] is not None]
    m2y = [m2[i] for i in range(bars) if m2[i] is not None]
    if m2x:
        ax.plot(m2x, m2y, color=GREEN, linewidth=1.7, zorder=5)
    ubx, uby = step_xy(x, ub)
    if ubx:
        ax.plot(ubx, uby, color=PURPLE, linewidth=2.5, zorder=6)

    draw_candles(ax, x, O, H, L, C, yr)

    # 조건 성립 봉 표시(작은 원)
    cidx = sig_marker_indices(cnd)
    for i in cidx:
        ax.scatter([x[i]], [L[i] - yr * 0.018], s=26, color=PURPLE, marker="o", zorder=7,
                   edgecolors="#0b0e14", linewidths=0.5)

    idx = sig_marker_indices(sig)
    for k, i in enumerate(idx):
        is_last = (k == len(idx) - 1)
        draw_arrow(ax, x[i], L[i] - yr * 0.045, RED if is_last else CYAN, size=190 if is_last else 84)

    draw_price_guides(ax, C[-1], ctx["C"][-2] if n >= 2 else None, yr)

    add_title(fig, ctx, "super_conv")
    add_legend(fig, [
        legend_line("기준선 Uperband (ValueWhen 조건 C)", PURPLE, lw=2.5),
        legend_line("M1 (MACD↑ 이후 EMA20 최고)", ORANGE, lw=1.7),
        legend_line("M2 (MACD↓ 이후 EMA20 최저)", GREEN, lw=1.7),
        legend_line("EMA20", YELLOW, lw=1.5),
        legend_line("조건 성립 ●", PURPLE, ls="None", marker="o", lw=0),
        legend_line("수렴신호 ▲", CYAN, ls="None", marker="^", lw=0),
        legend_line("최근 신호 ▲", RED, ls="None", marker="^", lw=0),
    ], ncol=7)

    m1v = ind["m1"][-1]
    m2v = ind["m2"][-1]
    foot = ("종가 %s (%+.2f%%) · 기준선(Uperband) %s · M1 %s · M2 %s · EMA20 %s · MACD %s"
            % (format(C[-1], ",.0f"), chg_pct(ctx),
               format(ub[-1], ",.1f") if ub[-1] is not None else "-",
               format(m1v, ",.1f") if m1v is not None else "-",
               format(m2v, ",.1f") if m2v is not None else "-",
               format(e20[-1], ",.1f"), format(ind["mcd"][-1], "+,.1f")))
    if idx:
        foot += "\n최근 수렴신호: %s (%s)" % (fmt_date(ctx["dates"][start + idx[-1]]),
                                            "오늘 신호 ▲" if sig[-1] else "이전 봉")
    if cidx:
        foot += " · 최근 조건 성립: %s" % fmt_date(ctx["dates"][start + cidx[-1]])
    add_footer(fig, foot)
    fig.savefig(out_path, facecolor=BG, bbox_inches=None)
    plt.close(fig)


def render_super_base(ctx, ind, out_path, args):
    n, bars, start = ctx["n"], ctx["bars"], ctx["start"]
    x = np.arange(bars)
    O, H, L, C = ctx["O"][start:], ctx["H"][start:], ctx["L"][start:], ctx["C"][start:]
    base = ind["base"][start:]
    e5 = ind["e5"][start:]
    e8 = ind["e8"][start:]
    CM = ind["CM"][start:]
    DM = ind["DM"][start:]
    yr = max(H) - min(L)

    vals = list(H) + list(L) + list(e5) + list(e8) + list(CM)
    vals += [v for v in base if v is not None]
    y_lo = min(vals) - yr * 0.10
    y_hi = max(vals) + yr * 0.06

    fig = make_fig()
    ax = fig.add_axes([0.058, 0.135, 0.795, 0.735])
    style_axes(ax, (-0.8, bars - 0.2), (y_lo, y_hi))
    set_x_ticks(ax, ctx)

    # 바닥선 (주황/노란 계단선)
    bx, by = step_xy(x, base)
    if bx:
        ax.plot(bx, by, color=ORANGE, linewidth=2.6, zorder=6, solid_capstyle="round")
    ax.plot(x, CM, color=YELLOW, linewidth=1.9, zorder=5)
    ax.plot(x, DM, color="#a3a3a3", linewidth=1.0, linestyle=(0, (3, 2)), alpha=0.55, zorder=4)
    ax.plot(x, e5, color="#f472b6", linewidth=1.35, zorder=4)
    ax.plot(x, e8, color="#60a5fa", linewidth=1.5, zorder=4)

    draw_candles(ax, x, O, H, L, C, yr)

    # 바닥선 CrossDown(리셋) 자리 표시(작은 회색 점)
    cdx = [x[i] for i in range(bars) if ind["crossdown"][start + i]]
    cdy = [base[i] for i in range(bars) if ind["crossdown"][start + i]]
    if cdx:
        ax.scatter(cdx, cdy, s=22, color="#94a3b8", marker="o", zorder=7,
                   edgecolors="#0b0e14", linewidths=0.5)

    sig = ind["sig"][start:]
    idx = sig_marker_indices(sig)
    for k, i in enumerate(idx):
        is_last = (k == len(idx) - 1)
        draw_arrow(ax, x[i], L[i] - yr * 0.028, RED if is_last else YELLOW,
                   size=190 if is_last else 82)

    draw_price_guides(ax, C[-1], ctx["C"][-2] if n >= 2 else None, yr)

    add_title(fig, ctx, "super_base")
    add_legend(fig, [
        legend_line("바닥선 (LowestSince M26, 주황 계단선)", ORANGE, lw=2.6),
        legend_line("EMA5", "#f472b6", lw=1.35),
        legend_line("EMA8", "#60a5fa", lw=1.5),
        legend_line("CM (양봉 20봉 종가평균)", YELLOW, lw=1.9),
        legend_line("DM (음봉 20봉 종가평균, 참고)", "#a3a3a3", lw=1.0, ls=(0, (3, 2))),
        legend_line("바닥선 CrossDown ●", "#94a3b8", ls="None", marker="o", lw=0),
        legend_line("돌파 신호 ▲", YELLOW, ls="None", marker="^", lw=0),
        legend_line("최근 신호 ▲", RED, ls="None", marker="^", lw=0),
    ], ncol=8)

    mt = ind["metrics"]
    base_last = mt["base"]
    hit_txt = "/".join("EMA%d" % k for k in mt["hit"]) if mt["hit"] else "없음"
    m0, m1, m2 = mt["mcd3"]
    foot = ("종가 %s (%+.2f%%) · 바닥선 %s · 당일 돌파 %s · CM %s (C>CM %s) · 당일 거래대금 %.0f억 · 거래량 %s"
            % (format(C[-1], ",.0f"), chg_pct(ctx),
               format(base_last, ",.1f") if base_last is not None else "-", hit_txt,
               format(mt["cm"], ",.1f"), "✓" if C[-1] > mt["cm"] else "미달", mt["val"],
               ("%.2f배" % mt["vratio"]) if mt["vratio"] is not None else "-"))
    foot += "\nMACD(12,26) %s→%s→%s (2일 연속 상승 %s) · CM>DM %s · DM %s" % (
        format(m0, ",.1f") if m0 is not None else "-",
        format(m1, ",.1f") if m1 is not None else "-", format(m2, ",.1f"),
        "✓" if (m0 is not None and m1 is not None and m2 > m1 > m0) else "미달",
        "✓" if mt["cm"] > mt["dm"] else "미달", format(mt["dm"], ",.1f"))
    if idx:
        foot += " · 최근 돌파 신호: %s (%s)" % (
            fmt_date(ctx["dates"][start + idx[-1]]), "오늘 ▲" if sig[-1] else "이전 봉")
    else:
        foot += " · 표시 구간 내 돌파 신호 없음"
    add_footer(fig, foot)
    fig.savefig(out_path, facecolor=BG, bbox_inches=None)
    plt.close(fig)


def calc_larry(ctx, k=0.5):
    n = ctx["n"]
    dates, O, H, L, C = ctx["dates"], ctx["O"], ctx["H"], ctx["L"], ctx["C"]
    line = [None] * n
    sig = [False] * n
    prev_m = None
    mo = mh = ml = pmh = pml = None
    last_info = {}
    for i in range(n):
        ym = str(dates[i])[:6]
        o, h, l, c = O[i], H[i], L[i], C[i]
        if prev_m is not None and ym != prev_m:
            pmh, pml = mh, ml
            mo, mh, ml = o, h, l
        elif prev_m is None:
            mo, mh, ml = o, h, l
        else:
            mh = max(mh, h)
            ml = min(ml, l)
        prev_m = ym
        if pmh is not None and pml is not None:
            val = mo + (pmh - pml) * k
            line[i] = val
            last_info = {"mo": mo, "pmh": pmh, "pml": pml, "val": val}
            if i > 0 and line[i - 1] is not None and C[i - 1] <= line[i - 1] and c > val:
                sig[i] = True
    return {"line": line, "sig": sig, "k": k, "info": last_info}


def render_larry(ctx, ind, out_path, args):
    n, bars, start = ctx["n"], ctx["bars"], ctx["start"]
    x = np.arange(bars)
    O, H, L, C = ctx["O"][start:], ctx["H"][start:], ctx["L"][start:], ctx["C"][start:]
    line = ind["line"][start:]
    yr = max(H) - min(L)

    vals = list(H) + list(L) + [v for v in line if v is not None]
    y_lo = min(vals) - yr * 0.08
    y_hi = max(vals) + yr * 0.06

    fig = make_fig()
    ax = fig.add_axes([0.058, 0.135, 0.795, 0.735])
    style_axes(ax, (-0.8, bars - 0.2), (y_lo, y_hi))
    set_x_ticks(ax, ctx)

    lx = [x[i] for i in range(bars) if line[i] is not None]
    ly = [line[i] for i in range(bars) if line[i] is not None]
    if lx:
        ax.plot(lx, ly, color="#00E640", linewidth=3.2, zorder=6, solid_capstyle="round", solid_joinstyle="round")

    draw_candles(ax, x, O, H, L, C, yr)

    sig = ind["sig"][start:]
    idx = sig_marker_indices(sig)
    for k, i in enumerate(idx):
        is_last = (k == len(idx) - 1)
        draw_arrow(ax, x[i], L[i] - yr * 0.028, RED if is_last else YELLOW,
                   size=190 if is_last else 82)

    draw_price_guides(ax, C[-1], ctx["C"][-2] if n >= 2 else None, yr)

    add_title(fig, ctx, "larry")
    add_legend(fig, [
        legend_line("월간직선 기준선 (MO + (PMH-PML)×%.1f)" % ind["k"], "#00E640", lw=3.2),
        legend_line("돌파 신호 ▲", YELLOW, ls="None", marker="^", lw=0),
        legend_line("최근 신호 ▲", RED, ls="None", marker="^", lw=0),
    ], ncol=3)

    info = ind["info"]
    val_now = info.get("val")
    foot = "종가 %s (%+.2f%%) · 월간직선 기준선 %s (당월 시가 %s + 전월 변동폭 %s × %.1f)" % (
        format(C[-1], ",.0f"), chg_pct(ctx),
        format(val_now, ",.0f") if val_now else "-",
        format(info.get("mo", 0), ",.0f"),
        format((info.get("pmh", 0) - info.get("pml", 0)), ",.0f"),
        ind["k"],
    )
    if idx:
        foot += "\n최근 돌파 신호: %s (%s)" % (
            fmt_date(ctx["dates"][start + idx[-1]]), "오늘 ▲" if sig[-1] else "이전 봉")
    add_footer(fig, foot)
    fig.savefig(out_path, facecolor=BG, bbox_inches=None)
    plt.close(fig)


def calc_new_month(ctx):
    n = ctx["n"]
    dates, H, C = ctx["dates"], ctx["H"], ctx["C"]
    line = [None] * n
    sig = [False] * n
    a3 = None
    cur = None
    prev_m = None
    last_info = {}
    for i in range(n):
        m = int(str(dates[i])[4:6])
        chg = prev_m is not None and m != prev_m
        if chg:
            cur = a3  # valuewhen(1, A2 != A2(1), A3(1))
            last_info = {"set_date": dates[i], "line": cur, "a3": a3}
        if chg and m != 12:
            a3 = H[i]  # 1~11월 월초 리셋
        else:
            a3 = H[i] if a3 is None else max(a3, H[i])
        prev_m = m
        line[i] = cur
        if i > 0 and line[i - 1] is not None and line[i] is not None \
                and C[i - 1] <= line[i - 1] and C[i] > line[i]:
            sig[i] = True
    return {"line": line, "sig": sig, "info": last_info}


def render_new_month(ctx, ind, out_path, args):
    n, bars, start = ctx["n"], ctx["bars"], ctx["start"]
    x = np.arange(bars)
    O, H, L, C = ctx["O"][start:], ctx["H"][start:], ctx["L"][start:], ctx["C"][start:]
    line = ind["line"][start:]
    yr = max(H) - min(L)

    vals = list(H) + list(L) + [v for v in line if v is not None]
    y_lo = min(vals) - yr * 0.08
    y_hi = max(vals) + yr * 0.06

    fig = make_fig()
    ax = fig.add_axes([0.058, 0.135, 0.795, 0.735])
    style_axes(ax, (-0.8, bars - 0.2), (y_lo, y_hi))
    set_x_ticks(ax, ctx)

    lx, ly = step_xy(x, line)
    if lx:
        ax.plot(lx, ly, color=ORANGE, linewidth=3.2, zorder=6,
                solid_capstyle="round", solid_joinstyle="round")

    draw_candles(ax, x, O, H, L, C, yr)

    # 월별 기준선 수치 라벨 (표시 구간 안에서 값이 바뀌는 월초 지점)
    prev = None
    for i in range(bars):
        v = line[i]
        if v is not None and (prev is None or abs(v - prev) > 1e-9):
            ax.annotate(format(v, ",.0f"), xy=(x[i], v), xytext=(2, 7), textcoords="offset points",
                        ha="left" if i < bars - 14 else "right", va="bottom", fontsize=8.0,
                        color="#111214", zorder=21,
                        bbox=dict(boxstyle="round,pad=0.22", fc=ORANGE, ec="none", alpha=0.92))
        prev = v
    if line[-1] is not None:
        mon = str(ctx["dates"][-1])[4:6].lstrip("0") + "월"
        ax.annotate("%s 기준선 %s" % (mon, format(line[-1], ",.0f")),
                    xy=(1.0, line[-1]), xycoords=("axes fraction", "data"), xytext=(6, 0),
                    textcoords="offset points", va="center", ha="left", fontsize=8.4, color="#111214",
                    bbox=dict(boxstyle="round,pad=0.28", fc=ORANGE, ec="none"),
                    annotation_clip=False, zorder=22)

    sig = ind["sig"][start:]
    idx = sig_marker_indices(sig)
    for k, i in enumerate(idx):
        is_last = (k == len(idx) - 1)
        draw_arrow(ax, x[i], L[i] - yr * 0.028, RED if is_last else YELLOW,
                   size=190 if is_last else 82)

    draw_price_guides(ax, C[-1], ctx["C"][-2] if n >= 2 else None, yr)

    add_title(fig, ctx, "new_month")
    add_legend(fig, [
        legend_line("new월시초돌파 기준선 (월 첫 거래일 고정, 주황 계단선)", ORANGE, lw=3.2),
        legend_line("돌파 신호 ▲", YELLOW, ls="None", marker="^", lw=0),
        legend_line("최근 신호 ▲", RED, ls="None", marker="^", lw=0),
    ], ncol=3)

    info = ind["info"]
    val_now = line[-1] if line[-1] is not None else info.get("line")
    foot = "종가 %s (%+.2f%%) · new월시초돌파 기준선 %s (설정일 %s, A3 = 직전 월 누적 고가)" % (
        format(C[-1], ",.0f"), chg_pct(ctx),
        format(val_now, ",.0f") if val_now is not None else "-",
        fmt_date(info["set_date"]) if info.get("set_date") is not None else "-",
    )
    if n >= 2 and len(ctx["C"]) >= 2:
        foot += " · 전일 종가 %s (기준선 %s) → 당일 종가 %s (기준선 %s)" % (
            format(ctx["C"][-2], ",.0f"),
            "이하" if (line[-2] is not None and ctx["C"][-2] <= line[-2]) else "초과",
            format(C[-1], ",.0f"),
            "초과 돌파" if (line[-1] is not None and C[-1] > line[-1]) else "미달",
        )
    if idx:
        foot += "\n최근 돌파 신호: %s (%s)" % (
            fmt_date(ctx["dates"][start + idx[-1]]), "오늘 ▲" if sig[-1] else "이전 봉")
    else:
        foot += "\n표시 구간 내 돌파 신호 없음"
    add_footer(fig, foot)
    fig.savefig(out_path, facecolor=BG, bbox_inches=None)
    plt.close(fig)


def render_bowl(ctx, ind, out_path, args):
    n, bars, start = ctx["n"], ctx["bars"], ctx["start"]
    m = bars
    # cloud positions: display p (0..m+25) ← 전역 t = start + p - 26
    FUT = 26
    px = np.arange(m + FUT)
    cloudA = np.full(m + FUT, np.nan)
    cloudB = np.full(m + FUT, np.nan)
    for p in range(m + FUT):
        t = start + p - 26
        if 0 <= t < n:
            cloudA[p] = ind["spanA"][t]
            cloudB[p] = ind["spanB"][t]

    x = np.arange(m)
    O, H, L, C = ctx["O"][start:], ctx["H"][start:], ctx["L"][start:], ctx["C"][start:]
    S20 = ind["SMA"][20][start:]
    S60 = ind["SMA"][60][start:]
    S120 = ind["SMA"][120][start:]
    S240 = ind["SMA"][240][start:]
    E168 = ind["E"][168][start:]
    E224 = ind["E"][224][start:]
    yr = max(H) - min(L)

    vals = list(H) + list(L) + list(cloudA[~np.isnan(cloudA)]) + list(cloudB[~np.isnan(cloudB)])
    for s in (S20, S60, S120, S240, E168, E224):
        vals += [v for v in s if v is not None]
    y_lo = min(vals) - yr * 0.10
    y_hi = max(vals) + yr * 0.06

    fig = make_fig(9.2)
    ax = fig.add_axes([0.058, 0.135, 0.795, 0.735])
    style_axes(ax, (-0.8, m + FUT + 0.4), (y_lo, y_hi))
    set_x_ticks(ax, ctx)

    bull = cloudA >= cloudB
    ax.fill_between(px, cloudA, cloudB, where=bull, color=GREEN, alpha=0.20, interpolate=False, zorder=1)
    ax.fill_between(px, cloudA, cloudB, where=~bull, color=RED, alpha=0.20, interpolate=False, zorder=1)
    ax.plot(px, cloudA, color="#4ade80", linewidth=1.2, alpha=0.9, zorder=2)
    ax.plot(px, cloudB, color="#f87171", linewidth=1.2, alpha=0.9, zorder=2)
    ax.axvline(m - 0.5, color="#6b7280", linewidth=0.8, linestyle=(0, (3, 3)), alpha=0.6, zorder=1)
    ax.text(m + 1.0, y_hi - (y_hi - y_lo) * 0.025, "선행스팬 26봉", fontsize=7.8, color="#6b7280", va="top")

    for arr, col, lw, ls in ((S20, "#facc15", 1.9, "-"), (S60, "#f472b6", 1.6, "-"),
                             (S120, "#60a5fa", 1.6, "-"), (S240, "#34d399", 1.6, "-"),
                             (E168, "#9ca3af", 1.1, (0, (2, 2))), (E224, "#e5e7eb", 1.2, (0, (5, 2)))):
        ax.plot(x, arr, color=col, linewidth=lw, linestyle=ls, alpha=0.9 if ls == "-" else 0.8, zorder=5)

    draw_candles(ax, x, O, H, L, C, yr)

    t_at = ind["types_at"][start:]
    offsets = {"A": (-0.24, 0.0), "B": (0.0, 0.0), "C": (0.24, 0.0)}
    colors = {"A": YELLOW, "B": CYAN, "C": PINK}
    last_type_idx = None
    for i in range(m):
        if t_at[i]:
            last_type_idx = i
    for i in range(m):
        if not t_at[i]:
            continue
        is_last_type = (i == last_type_idx)
        for t in t_at[i]:
            dx = offsets[t][0] if len(t_at[i]) > 1 else 0.0
            draw_arrow(ax, x[i] + dx, L[i] - yr * 0.028, colors[t],
                       size=(170 if is_last_type else 78), zorder=8)
            if len(t_at[i]) > 1:
                ax.text(x[i] + dx, L[i] - yr * 0.062, t, color=colors[t], fontsize=7.5, ha="center", va="top")

    draw_price_guides(ax, C[-1], ctx["C"][-2] if n >= 2 else None, yr)

    add_title(fig, ctx, "bowl")
    add_legend(fig, [
        legend_line("일목 구름대 (선행1·선행2, 26봉 선행)", GREEN, lw=1.2),
        legend_line("SMA20", "#facc15", lw=1.9),
        legend_line("SMA60", "#f472b6", lw=1.6),
        legend_line("SMA120", "#60a5fa", lw=1.6),
        legend_line("SMA240", "#34d399", lw=1.6),
        legend_line("EMA168", "#9ca3af", lw=1.1, ls=(0, (2, 2))),
        legend_line("EMA224", "#e5e7eb", lw=1.2, ls=(0, (5, 2))),
        legend_line("A형 ▲", YELLOW, ls="None", marker="^", lw=0),
        legend_line("B형 ▲", CYAN, ls="None", marker="^", lw=0),
        legend_line("C형 ▲", PINK, ls="None", marker="^", lw=0),
    ], ncol=10, y=0.925)

    dt = ind["detail"][-1] or {}
    foot = ("종가 %s (%+.2f%%) · 구름 두께 %.1f%% · 선행 구름 두께 %.1f%% · 224선 대비 %+.1f%% · 300일 고점 대비 %+.1f%% · EMA448 %.0f / 224 %.0f / 168 %.0f"
            % (format(C[-1], ",.0f"), chg_pct(ctx), dt.get("cur_thick", 0), dt.get("fwd_thick", 0),
               dt.get("vs224", 0), dt.get("dd300", 0), ind["E"][448][-1], ind["E"][224][-1], ind["E"][168][-1]))
    today = ind["types_at"][-1]
    foot += "\n오늘 봉 밥그릇 신호: %s" % (" · ".join(t + "형 ▲" for t in today) if today else "없음")
    if last_type_idx is not None:
        foot += " · 최근 신호 %s (%s형)" % (fmt_date(ctx["dates"][start + last_type_idx]), "/".join(t_at[last_type_idx]))
    add_footer(fig, foot)
    fig.savefig(out_path, facecolor=BG, bbox_inches=None)
    plt.close(fig)


def calc_turtle(ctx):
    n = ctx["n"]
    H, L, C, V = ctx["H"], ctx["L"], ctx["C"], ctx["V"]
    tt_n, tt_g2, tt_vp, tt_mul = 14, 10, 20, 2.0
    e14 = ema_series(C, tt_n)
    tr = [H[0] - L[0]]
    for i in range(1, n):
        pc = C[i - 1]
        tr.append(max(H[i] - L[i], abs(pc - H[i]), abs(pc - L[i])))
    atr = [0.0] * n
    run = 0.0
    for i in range(n):
        run += tr[i]
        if i >= tt_n:
            run -= tr[i - tt_n]
        atr[i] = run / min(i + 1, tt_n)
    ex = [0.0 if atr[i] <= 0 else (C[i] - e14[i]) / atr[i] for i in range(n)]
    upper = [None] * n
    for i in range(n):
        s = max(0, i - tt_g2)
        upper[i] = max(H[s:i]) if i > s else H[i]

    def valid_low(i):
        s = max(0, i - tt_vp + 1)
        thr = (sum(V[s:i + 1]) / (i + 1 - s)) * tt_mul / 100.0
        return L[i] if V[i] >= thr else upper[i]

    vl = [valid_low(i) for i in range(n)]
    vlow = [None] * n
    for i in range(n):
        if i < tt_g2:
            vlow[i] = vl[i]
        else:
            jh = min(vl[i - tt_g2:i])
            ll_ = min(L[i - tt_g2:i])
            vlow[i] = jh if jh < upper[i] else ll_
    sig = [False] * n
    for i in range(1, n):
        cu2 = ex[i - 1] <= -2 and ex[i] > -2
        cu1 = ex[i - 1] <= -1 and ex[i] > -1
        sig[i] = cu2 or (cu1 and vlow[i] < L[i])
    return {"e14": e14, "atr": atr, "ex": ex, "upper": upper, "vlow": vlow, "sig": sig}


def render_turtle(ctx, ind, out_path, args):
    n, bars, start = ctx["n"], ctx["bars"], ctx["start"]
    x = np.arange(bars)
    O, H, L, C = ctx["O"][start:], ctx["H"][start:], ctx["L"][start:], ctx["C"][start:]
    e14 = ind["e14"][start:]
    upper = ind["upper"][start:]
    vlow = ind["vlow"][start:]
    ex = ind["ex"][start:]
    sig = ind["sig"][start:]
    yr = max(H) - min(L)

    vals = list(H) + list(L) + list(e14) + [v for v in upper if v is not None] + [v for v in vlow if v is not None]
    y_lo = min(vals) - yr * 0.10
    y_hi = max(vals) + yr * 0.06

    fig = make_fig(9.2)
    ax = fig.add_axes([0.058, 0.395, 0.795, 0.475])
    ax2 = fig.add_axes([0.058, 0.135, 0.795, 0.215], sharex=ax)
    style_axes(ax, (-0.8, bars - 0.2), (y_lo, y_hi))
    exmin = float(np.min(ex)); exmax = float(np.max(ex))
    lo2 = min(exmin, -2.2) - 0.6
    hi2 = max(exmax, 0.4) + 0.6
    style_axes(ax2, (-0.8, bars - 0.2), (lo2, hi2))
    ax.tick_params(axis="x", labelbottom=False)
    set_x_ticks(ax2, ctx)

    ax.plot(x, e14, color=YELLOW, linewidth=1.7, zorder=5)
    ux, uy = step_xy(x, upper)
    if ux:
        ax.plot(ux, uy, color=ORANGE, linewidth=1.3, linestyle=(0, (5, 3)), zorder=4)
    vx, vy = step_xy(x, vlow)
    if vx:
        ax.plot(vx, vy, color=GREEN, linewidth=2.0, zorder=6)
    draw_candles(ax, x, O, H, L, C, yr)

    idx = sig_marker_indices(sig)
    for k, i in enumerate(idx):
        is_last = (k == len(idx) - 1)
        draw_arrow(ax, x[i], L[i] - yr * 0.028, RED if is_last else YELLOW,
                   size=170 if is_last else 78)
    draw_price_guides(ax, C[-1], ctx["C"][-2] if n >= 2 else None, yr)

    ax2.axhline(-2.0, color=ROSE, linewidth=1.0, linestyle=(0, (4, 3)), zorder=3)
    ax2.axhline(-1.0, color=CYAN, linewidth=1.0, linestyle=(0, (4, 3)), zorder=3)
    ax2.axhline(0.0, color=GRID, linewidth=0.8, zorder=1)
    ax2.plot(x, ex, color="#f8fafc", linewidth=1.8, zorder=5)
    ax2.text(0.0, 1.03, "익절ATR = (C − EMA14) / avg(TR,14) · −2선(분홍) / −1선(하늘) 상향 돌파",
             transform=ax2.transAxes, fontsize=8.2, color=MUTED, va="bottom", ha="left")

    add_title(fig, ctx, "turtle")
    add_legend(fig, [
        legend_line("EMA14", YELLOW, lw=1.7),
        legend_line("상한 (직전 10봉 최고가)", ORANGE, lw=1.3, ls="--"),
        legend_line("유효최저점", GREEN, lw=2.0),
        legend_line("터틀신호 ▲", YELLOW, ls="None", marker="^", lw=0),
        legend_line("최근 신호 ▲", RED, ls="None", marker="^", lw=0),
        legend_line("익절ATR −2 / −1", CYAN, lw=1.0),
    ], ncol=6, y=0.928)

    foot = "종가 %s (%+.2f%%) · 익절ATR %.2f (전일 %.2f) · 유효최저점 %s / 오늘 저가 %s · 상한 %s" % (
        format(C[-1], ",.0f"), chg_pct(ctx), ex[-1], ex[-2] if n >= 2 else 0.0,
        format(vlow[-1], ",.0f") if vlow[-1] is not None else "-",
        format(L[-1], ",.0f"),
        format(upper[-1], ",.0f") if upper[-1] is not None else "-")
    if idx:
        foot += "\n최근 터틀신호: %s (%s)" % (
            fmt_date(ctx["dates"][start + idx[-1]]), "오늘 ▲" if sig[-1] else "이전 봉")
    else:
        foot += "\n표시 구간 내 터틀신호 없음"
    add_footer(fig, foot)
    fig.savefig(out_path, facecolor=BG, bbox_inches=None)
    plt.close(fig)


# ---------------------------------------------------------------- main
def calc_ichimoku4(ctx):
    n = ctx["n"]
    H, L = ctx["H"], ctx["L"]
    tenkan = [0.0] * n
    kijun = [0.0] * n
    spanA = [0.0] * n
    spanB = [0.0] * n
    for i in range(n):
        s9, s26, s52 = max(0, i - 8), max(0, i - 25), max(0, i - 51)
        tenkan[i] = (max(H[s9:i + 1]) + min(L[s9:i + 1])) / 2.0
        kijun[i] = (max(H[s26:i + 1]) + min(L[s26:i + 1])) / 2.0
        spanA[i] = (tenkan[i] + kijun[i]) / 2.0
        spanB[i] = (max(H[s52:i + 1]) + min(L[s52:i + 1])) / 2.0
    # 차트 현재 자리 선행스팬(shift 25): 현재 봉 t의 구름 = raw[t-25]
    cloud2 = [None] * n
    for i in range(n):
        if i >= 25:
            cloud2[i] = spanB[i - 25]
    sig = [False] * n
    mode = [None] * n
    for i in range(26, n):
        cs, csp = cloud2[i], cloud2[i - 1]
        if cs is None or csp is None:
            continue
        rise4 = (tenkan[i] > tenkan[i - 1] and kijun[i] > kijun[i - 1]
                 and spanA[i] > spanA[i - 1] and spanB[i] > spanB[i - 1])
        if not rise4:
            continue
        tk_cross = tenkan[i - 1] <= csp and tenkan[i] > cs
        kj_cross = kijun[i - 1] <= csp and kijun[i] > cs
        if tk_cross and kj_cross:
            sig[i] = True
            mode[i] = "동시돌파"
        elif tenkan[i] > cs and kijun[i] > cs and (tk_cross or kj_cross):
            sig[i] = True
            mode[i] = "전환돌파" if tk_cross else "기준돌파"
    return {"tenkan": tenkan, "kijun": kijun, "spanA": spanA, "spanB": spanB,
            "cloud2": cloud2, "sig": sig, "mode": mode}


def render_ichimoku4(ctx, ind, out_path, args):
    n, bars, start = ctx["n"], ctx["bars"], ctx["start"]
    FUT = 25  # shift 25: raw[t-25]를 현재 봉 t에 표시, 오른쪽으로 25봉 구름 연장
    x = np.arange(bars)
    O, H, L, C = ctx["O"][start:], ctx["H"][start:], ctx["L"][start:], ctx["C"][start:]
    tenkan = ind["tenkan"][start:]
    kijun = ind["kijun"][start:]
    # 구름 표시 좌표 q: start..n-1+FUT → raw index q-25
    tot = bars + FUT
    cA = np.full(tot, np.nan)
    cB = np.full(tot, np.nan)
    for k in range(tot):
        j = start + k - FUT
        if 0 <= j < n:
            cA[k] = ind["spanA"][j]
            cB[k] = ind["spanB"][j]
    cloud2 = ind["cloud2"][start:]
    yr = max(H) - min(L)

    vals = list(H) + list(L) + list(tenkan) + list(kijun)
    vals += list(cA[~np.isnan(cA)]) + list(cB[~np.isnan(cB)])
    y_lo = min(vals) - yr * 0.09
    y_hi = max(vals) + yr * 0.06

    fig = make_fig(9.2)
    ax = fig.add_axes([0.058, 0.135, 0.795, 0.735])
    style_axes(ax, (-0.8, bars + FUT + 0.4), (y_lo, y_hi))
    set_x_ticks(ax, ctx)

    px = np.arange(tot)
    bull = cA >= cB
    ax.fill_between(px, cA, cB, where=bull, color=GREEN, alpha=0.20, interpolate=False, zorder=1)
    ax.fill_between(px, cA, cB, where=~bull, color=RED, alpha=0.20, interpolate=False, zorder=1)
    ax.plot(px, cA, color="#4ade80", linewidth=1.25, alpha=0.9, zorder=2)
    ax.plot(px, cB, color="#f87171", linewidth=1.6, alpha=0.95, zorder=2)
    ax.axvline(bars - 0.5, color="#6b7280", linewidth=0.8, linestyle=(0, (3, 3)), alpha=0.6, zorder=1)
    ax.text(bars + 0.8, y_hi - (y_hi - y_lo) * 0.025, "선행스팬 25봉", fontsize=7.8, color="#6b7280", va="top")

    ax.plot(x, tenkan, color=CYAN, linewidth=1.7, zorder=5)
    ax.plot(x, kijun, color=ORANGE, linewidth=1.9, zorder=5)
    draw_candles(ax, x, O, H, L, C, yr)

    sig = ind["sig"][start:]
    mode = ind["mode"][start:]
    idx = sig_marker_indices(sig)
    for k, i in enumerate(idx):
        is_last = (k == len(idx) - 1)
        draw_arrow(ax, x[i], L[i] - yr * 0.028, RED if is_last else YELLOW,
                   size=190 if is_last else 82)
        if is_last and mode[i]:
            ax.annotate(mode[i], xy=(x[i], L[i] - yr * 0.045), xytext=(0, -4), textcoords="offset points",
                        ha="center", va="top", fontsize=7.8, color=RED, zorder=22)

    if cloud2[-1] is not None:
        ax.annotate("선행2 %s" % format(cloud2[-1], ",.0f"), xy=(bars - 1, cloud2[-1]),
                    xytext=(6, -10), textcoords="offset points", ha="left", va="top", fontsize=8.0,
                    color="#111214", zorder=22,
                    bbox=dict(boxstyle="round,pad=0.24", fc="#f87171", ec="none"), annotation_clip=False)

    draw_price_guides(ax, C[-1], ctx["C"][-2] if n >= 2 else None, yr)

    add_title(fig, ctx, "ichimoku4")
    add_legend(fig, [
        legend_line("전환선 (9)", CYAN, lw=1.7),
        legend_line("기준선 (26)", ORANGE, lw=1.9),
        legend_line("구름대 선행1·선행2 (shift 25)", GREEN, lw=1.2),
        legend_line("선행스팬2 현재 자리", "#f87171", lw=1.6),
        legend_line("일목4선돌파 ▲", YELLOW, ls="None", marker="^", lw=0),
        legend_line("최근 신호 ▲", RED, ls="None", marker="^", lw=0),
    ], ncol=6, y=0.928)

    foot = "종가 %s (%+.2f%%) · 전환선 %s / 기준선 %s · 선행스팬2(현재 자리) %s" % (
        format(C[-1], ",.0f"), chg_pct(ctx),
        format(tenkan[-1], ",.0f"), format(kijun[-1], ",.0f"),
        format(cloud2[-1], ",.0f") if cloud2[-1] is not None else "-")
    if n >= 2:
        foot += " · 4선 상승 %s · 전환 %s / 기준 %s" % (
            "✓" if (ind["tenkan"][-1] > ind["tenkan"][-2] and ind["kijun"][-1] > ind["kijun"][-2]
                    and ind["spanA"][-1] > ind["spanA"][-2] and ind["spanB"][-1] > ind["spanB"][-2]) else "✗",
            "돌파" if (cloud2[-1] is not None and tenkan[-1] > cloud2[-1]) else "아래",
            "돌파" if (cloud2[-1] is not None and kijun[-1] > cloud2[-1]) else "아래")
    if idx:
        foot += "\n최근 일목4선돌파: %s (%s·%s)" % (
            fmt_date(ctx["dates"][start + idx[-1]]), mode[idx[-1]] or "",
            "오늘 ▲" if sig[-1] else "이전 봉")
    else:
        foot += "\n표시 구간 내 일목4선돌파 신호 없음"
    add_footer(fig, foot)
    fig.savefig(out_path, facecolor=BG, bbox_inches=None)
    plt.close(fig)


def calc_ichimoku_yang(ctx):
    """일목-양운전환 (일봉, 9·26·52, shift 25) + 수박-origina / 수박 upgrade."""
    n = ctx["n"]
    H, L, C = ctx["H"], ctx["L"], ctx["C"]
    tenkan = [0.0] * n
    kijun = [0.0] * n
    spanA = [0.0] * n
    spanB = [0.0] * n
    for i in range(n):
        s9, s26, s52 = max(0, i - 8), max(0, i - 25), max(0, i - 51)
        tenkan[i] = (max(H[s9:i + 1]) + min(L[s9:i + 1])) / 2.0
        kijun[i] = (max(H[s26:i + 1]) + min(L[s26:i + 1])) / 2.0
        spanA[i] = (tenkan[i] + kijun[i]) / 2.0
        spanB[i] = (max(H[s52:i + 1]) + min(L[s52:i + 1])) / 2.0
    curA = [None] * n
    curB = [None] * n
    for i in range(25, n):
        curA[i] = spanA[i - 25]
        curB[i] = spanB[i - 25]
    sig = [False] * n
    mode = [None] * n
    for i in range(26, n):
        if curA[i] is None or curB[i] is None:
            continue
        cA, cB = curA[i], curB[i]
        common = (tenkan[i] > tenkan[i - 1] and kijun[i] > kijun[i - 1]
                  and C[i] > max(cA, cB) and C[i] > H[i - 1])
        if not common:
            continue
        yg = (spanA[i - 1] <= spanB[i - 1] and spanA[i] > spanB[i])
        if yg:
            fr = (spanA[i] > spanA[i - 1] and spanB[i] > spanB[i - 1])
            sig[i] = True
            mode[i] = "양운전환+4선" if fr else "양운전환"
    return {"tenkan": tenkan, "kijun": kijun, "spanA": spanA, "spanB": spanB,
            "curA": curA, "curB": curB, "sig": sig, "mode": mode,
            "subak": calc_subak(ctx)}


def calc_riemann_sig1(ctx):
    """리만 신호1_바닥변곡 (p1=7 p2=13 p3=23 p4=29 k=0.608). check.sh 구현과 동일.
    FZ=eavg(C,7)*0.58+eavg(C,13)*0.42; SZ=eavg(C,23)*0.53+eavg(C,29)*0.47; ZM=FZ-SZ
    Bot=LowestSince(1,CrossDown(ZM,0), SZ-ATR(29)*k); St=if(FZ>Bot,1,0)
    Lch=St*CountSince(CrossUp(St,0.5), St==1 And C>FZ And C>O); 신호=CrossUp(Lch,0.5)"""
    n, C, O, H, L = ctx["n"], ctx["C"], ctx["O"], ctx["H"], ctx["L"]
    p1, p2, p3, p4, k = 7, 13, 23, 29, 0.608
    e1 = ema_series(C, p1)
    e2 = ema_series(C, p2)
    e3 = ema_series(C, p3)
    e4 = ema_series(C, p4)
    FZ = [e1[i] * 0.58 + e2[i] * 0.42 for i in range(n)]
    SZ = [e3[i] * 0.53 + e4[i] * 0.47 for i in range(n)]
    ZM = [FZ[i] - SZ[i] for i in range(n)]
    tr = [H[0] - L[0]]
    for i in range(1, n):
        tr.append(max(H[i] - L[i], abs(H[i] - C[i - 1]), abs(L[i] - C[i - 1])))
    atr = [0.0] * n
    run = 0.0
    for i in range(n):
        run += tr[i]
        if i >= p4:
            run -= tr[i - p4]
        atr[i] = run / min(i + 1, p4)
    Bot = [0.0] * n
    cur = None
    for i in range(n):
        val = SZ[i] - atr[i] * k
        cd = i > 0 and ZM[i - 1] >= 0 and ZM[i] < 0
        if cd or cur is None:
            cur = val
        elif val < cur:
            cur = val
        Bot[i] = cur
    St = [1 if FZ[i] > Bot[i] else 0 for i in range(n)]
    Lch = [0] * n
    cnt = 0
    for i in range(n):
        if i > 0 and St[i - 1] == 0 and St[i] == 1:
            cnt = 0
        if St[i] == 1 and C[i] > FZ[i] and C[i] > O[i]:
            cnt += 1
        Lch[i] = St[i] * cnt
    sig = [False] * n
    for i in range(1, n):
        sig[i] = (Lch[i - 1] == 0 and Lch[i] >= 1)
    return {"FZ": FZ, "SZ": SZ, "ZM": ZM, "ATR": atr, "Bot": Bot, "St": St, "Lch": Lch, "sig": sig}


def calc_subak(ctx):
    """수박-origina / 수박 upgrade (키움 일봉 지표, period 26·d1 2.5·크기1 7.5·크기2 4.5).
    ma(c,p,지수)=eavg, a1(25)=25봉 전 a1, 불꽃=종가, 이평간이격 1·장기이격 15·이평 5."""
    n = ctx["n"]
    H, L, C = ctx["H"], ctx["L"], ctx["C"]
    period, d1, k1, k2 = 26, 2.5, 7.5, 4.5
    gap_ma, gap_long, ma_s = 1.0, 15.0, 5
    e5 = ema_series(C, 5)
    e26 = ema_series(C, period)
    e112 = ema_series(C, 112)
    e224 = ema_series(C, 224)
    e448 = ema_series(C, 448)
    typ = [(C[i] + H[i] + L[i]) / 3.0 for i in range(n)]
    a1 = [0.0] * n
    for i in range(n):
        s = max(0, i - period + 1)
        seg = typ[s:i + 1]
        mu = sum(seg) / len(seg)
        sd = (sum((x - mu) ** 2 for x in seg) / len(seg)) ** 0.5
        a1[i] = e26[i] + d1 * sd
    subak = [None] * n
    for i in range(25, n):
        subak[i] = a1[i - 25] / k1

    o_x = [None] * n
    o_y = [None] * n
    o_peel = [None] * n
    u_x = [None] * n
    u_y = [None] * n
    u_peel = [None] * n
    for i in range(n):
        s = subak[i]
        if s is None:
            continue
        b1 = C[i] / k1
        b2 = C[i] / k2
        # 수박-origina  수식1(수박지표-ori) / 수식2(수박) / 수식3(껍질)
        x1 = 0.0 if e224[i] > e448[i] else s
        xv = x1 if e112[i] > e224[i] else s
        y1 = b2 if s < b1 else b1
        y2 = 0.0 if e224[i] > e448[i] else y1
        yv = y2 if e112[i] > e224[i] else y1
        o_x[i] = xv
        o_y[i] = yv
        o_peel[i] = min(xv, yv)
        # 수박 upgrade  수식1(수박지표 업) / 수식2(수박) / 수식3(껍질)
        cond = (e112[i] * (100.0 + gap_ma) / 100.0 < e224[i]
                and e224[i] * (100.0 + gap_ma) / 100.0 < e448[i]
                and C[i] <= e224[i] * (100.0 + gap_long) / 100.0
                and e5[i] > e112[i])
        ux1 = s if cond else 0.0
        uxv = 0.0 if C[i] < e112[i] else ux1
        uy1 = y1
        uy2 = uy1 if cond else 0.0
        uyv = 0.0 if C[i] < e112[i] else uy2
        u_x[i] = uxv
        u_y[i] = uyv
        u_peel[i] = min(uxv, uyv)
    return {"o_x": o_x, "o_y": o_y, "o_peel": o_peel,
            "u_x": u_x, "u_y": u_y, "u_peel": u_peel,
            "e112": e112, "e224": e224, "e448": e448}


def _subak_panel(ax, x, ctx, title, sx, sy, sp, show_xticks):
    finite = [v for v in list(sx) + list(sy) + list(sp) if not np.isnan(v)]
    vmax = max(finite) if finite else 0.0
    all_zero = (vmax <= 0)
    if all_zero:
        style_axes(ax, (-0.8, len(x) - 0.2), (0.0, 1.0), show_xticks=show_xticks)
        ax.set_yticks([])
    else:
        style_axes(ax, (-0.8, len(x) - 0.2), (0.0, vmax * 1.22), show_xticks=show_xticks)
    if show_xticks:
        set_x_ticks(ax, ctx)
    ax.axhline(0, color="#4b5563", linewidth=0.8, alpha=0.8, zorder=1)
    vx = np.nan_to_num(sx, nan=0.0)
    vy = np.nan_to_num(sy, nan=0.0)
    vp = np.nan_to_num(sp, nan=0.0)
    # 키움 수박지표 동일 면 채우기: 수식1(파랑) · 수식2(빨강) · 수식3 껍질(초록)
    # 껍질 = min(x, y) 이므로: x>y 구간은 초록 위 파랑, y>x 구간은 초록 위 빨강으로 표시됨
    ax.fill_between(x, 0, vx, color="#0033cc", alpha=1.0, linewidth=0, zorder=2)
    ax.fill_between(x, 0, vy, color="#e50000", alpha=1.0, linewidth=0, zorder=3)
    ax.fill_between(x, 0, vp, color="#008000", alpha=1.0, linewidth=0, zorder=4)
    ax.text(0.006, 0.94, title, transform=ax.transAxes, ha="left", va="top",
            fontsize=9.4, color="#f8fafc", zorder=30)
    if all_zero:
        ax.axhline(0, color="#22c55e", linewidth=1.8, zorder=5)
        ax.text(0.5, 0.5, "표시 구간 내 조건 충족 없음 (값 0)", transform=ax.transAxes,
                ha="center", va="center", fontsize=8.8, color="#6b7280", zorder=30)

    def _last(a):
        for v in reversed(a):
            if not np.isnan(v):
                return format(v, ",.0f")
        return "-"
    handles = [
        Patch(facecolor="#0033cc", label="수박지표 %s" % _last(sx)),
        Patch(facecolor="#e50000", label="수박 %s" % _last(sy)),
        Patch(facecolor="#008000", label="껍질 %s" % _last(sp)),
    ]
    ax.legend(handles=handles, loc="upper right", ncol=3, frameon=False, fontsize=8.0,
              handlelength=1.2, columnspacing=1.0, handletextpad=0.4,
              labelcolor="#cbd5e1", borderaxespad=0.25)


def render_ichimoku_yang(ctx, ind, out_path, args):
    """일목-양운전환 전용 3단 차트: 메인 일목균형표 + 수박-origina + 수박 upgrade."""
    n, bars, start = ctx["n"], ctx["bars"], ctx["start"]
    FUT = 25  # shift 25: raw[t-25]를 현재 봉 t에 표시, 오른쪽으로 25봉 구름 연장
    x = np.arange(bars)
    O, H, L, C = ctx["O"][start:], ctx["H"][start:], ctx["L"][start:], ctx["C"][start:]
    tenkan = ind["tenkan"][start:]
    kijun = ind["kijun"][start:]
    tot = bars + FUT
    cA = np.full(tot, np.nan)
    cB = np.full(tot, np.nan)
    for k in range(tot):
        j = start + k - FUT
        if 0 <= j < n:
            cA[k] = ind["spanA"][j]
            cB[k] = ind["spanB"][j]
    curA = ind["curA"][start:]
    curB = ind["curB"][start:]
    yr = max(H) - min(L)

    vals = list(H) + list(L) + list(tenkan) + list(kijun)
    vals += list(cA[~np.isnan(cA)]) + list(cB[~np.isnan(cB)])
    y_lo = min(vals) - yr * 0.09
    y_hi = max(vals) + yr * 0.06

    fig = make_fig(8.8)
    ax = fig.add_axes([0.048, 0.280, 0.880, 0.600])
    style_axes(ax, (-0.8, bars + FUT + 0.4), (y_lo, y_hi))
    set_x_ticks(ax, ctx)
    ax.tick_params(axis="x", labelbottom=False)

    px = np.arange(tot)
    bull = cA >= cB
    ax.fill_between(px, cA, cB, where=bull, color=GREEN, alpha=0.20, interpolate=False, zorder=1)
    ax.fill_between(px, cA, cB, where=~bull, color=RED, alpha=0.20, interpolate=False, zorder=1)
    ax.plot(px, cA, color="#4ade80", linewidth=1.25, alpha=0.9, zorder=2)
    ax.plot(px, cB, color="#f87171", linewidth=1.6, alpha=0.95, zorder=2)
    ax.axvline(bars - 0.5, color="#6b7280", linewidth=0.8, linestyle=(0, (3, 3)), alpha=0.6, zorder=1)
    ax.text(bars + 0.8, y_hi - (y_hi - y_lo) * 0.025, "선행스팬 25봉", fontsize=7.8, color="#6b7280", va="top")

    ax.plot(x, tenkan, color=CYAN, linewidth=1.7, zorder=5)
    ax.plot(x, kijun, color=ORANGE, linewidth=1.9, zorder=5)
    draw_candles(ax, x, O, H, L, C, yr)

    sig = ind["sig"][start:]
    mode = ind["mode"][start:]
    idx = sig_marker_indices(sig)
    show_idx = idx[-12:]
    for k, i in enumerate(show_idx):
        is_last = (k == len(show_idx) - 1)
        draw_arrow(ax, x[i], L[i] - yr * 0.028, RED if is_last else YELLOW,
                   size=190 if is_last else 78)
        if is_last and mode[i]:
            ax.annotate(mode[i], xy=(x[i], L[i] - yr * 0.045), xytext=(-7, -2), textcoords="offset points",
                        ha="right", va="top", fontsize=7.8, color=RED, zorder=22)

    if curA[-1] is not None and curB[-1] is not None:
        top_c = max(curA[-1], curB[-1])
        ax.annotate("구름 상단 %s" % format(top_c, ",.0f"), xy=(bars - 1, top_c),
                    xytext=(6, 8), textcoords="offset points", ha="left", va="bottom", fontsize=8.0,
                    color="#111214", zorder=22,
                    bbox=dict(boxstyle="round,pad=0.24", fc="#4ade80", ec="none"), annotation_clip=False)

    draw_price_guides(ax, C[-1], ctx["C"][-2] if n >= 2 else None, yr)

    add_title(fig, ctx, "ichimoku_yang")
    add_legend(fig, [
        legend_line("전환선 (9)", CYAN, lw=1.7),
        legend_line("기준선 (26)", ORANGE, lw=1.9),
        legend_line("구름대 선행1·선행2 (shift 25)", GREEN, lw=1.2),
        legend_line("일목-양운전환 ▲", YELLOW, ls="None", marker="^", lw=0),
        legend_line("최근 포착 ▲", RED, ls="None", marker="^", lw=0),
    ], ncol=5, y=0.922)

    sb = ind["subak"]

    def _arr(a):
        return np.array([np.nan if v is None else float(v) for v in a[start:]], dtype=float)

    axA = fig.add_axes([0.048, 0.184, 0.880, 0.080])
    _subak_panel(axA, x, ctx, "수박지표-up", _arr(sb["u_x"]), _arr(sb["u_y"]), _arr(sb["u_peel"]), False)
    axB = fig.add_axes([0.048, 0.090, 0.880, 0.080])
    _subak_panel(axB, x, ctx, "수박지표-ori", _arr(sb["o_x"]), _arr(sb["o_y"]), _arr(sb["o_peel"]), True)

    def _fv(v):
        return format(v, ",.0f") if v is not None else "-"

    foot = "종가 %s (%+.2f%%) · 전환선 %s / 기준선 %s · 선행스팬1(현재) %s / 선행스팬2(현재) %s · 구름 상단 %s" % (
        format(C[-1], ",.0f"), chg_pct(ctx),
        format(tenkan[-1], ",.0f"), format(kijun[-1], ",.0f"),
        _fv(curA[-1]), _fv(curB[-1]),
        _fv(max(curA[-1], curB[-1]) if (curA[-1] is not None and curB[-1] is not None) else None))
    if n >= 2:
        foot += " · 전환 %s / 기준 %s / 구름상단 %s / 전일고가 %s" % (
            "상승" if ind["tenkan"][-1] > ind["tenkan"][-2] else "하락",
            "상승" if ind["kijun"][-1] > ind["kijun"][-2] else "하락",
            "돌파" if (curA[-1] is not None and C[-1] > max(curA[-1], curB[-1])) else "아래",
            "돌파" if C[-1] > H[-2] else "아래")
    foot += "\n수박-origina: 수박지표-ori %s · 수박 %s · 껍질 %s  |  수박 upgrade: 수박지표 업 %s · 수박 %s · 껍질 %s" % (
        _fv(sb["o_x"][-1]), _fv(sb["o_y"][-1]), _fv(sb["o_peel"][-1]),
        _fv(sb["u_x"][-1]), _fv(sb["u_y"][-1]), _fv(sb["u_peel"][-1]))
    if idx:
        foot += "  |  최근 일목-양운전환: %s (%s·%s)" % (
            fmt_date(ctx["dates"][start + idx[-1]]), mode[idx[-1]] or "",
            "오늘 ▲" if sig[-1] else "이전 봉")
    else:
        foot += "  |  표시 구간 내 일목-양운전환 신호 없음"
    add_footer(fig, foot, y=0.008)
    fig.savefig(out_path, facecolor=BG, bbox_inches=None)
    plt.close(fig)


def render_riemann_sig1(ctx, ind, out_path, args):
    n, bars, start = ctx["n"], ctx["bars"], ctx["start"]
    x = np.arange(bars)
    O, H, L, C = ctx["O"][start:], ctx["H"][start:], ctx["L"][start:], ctx["C"][start:]
    FZ = ind["FZ"][start:]
    SZ = ind["SZ"][start:]
    Bot = ind["Bot"][start:]
    sig = ind["sig"][start:]
    yr = max(H) - min(L)

    vals = list(H) + list(L) + list(FZ) + list(SZ) + list(Bot)
    y_lo = min(vals) - yr * 0.10
    y_hi = max(vals) + yr * 0.06

    fig = make_fig()
    ax = fig.add_axes([0.058, 0.135, 0.795, 0.735])
    style_axes(ax, (-0.8, bars - 0.2), (y_lo, y_hi))
    set_x_ticks(ax, ctx)

    ax.plot(x, SZ, color=PURPLE, linewidth=1.6, zorder=4, alpha=0.9)
    ax.plot(x, FZ, color=YELLOW, linewidth=1.9, zorder=5)
    bx, by = step_xy(x, Bot)
    if bx:
        ax.plot(bx, by, color=GREEN, linewidth=2.1, zorder=6)

    draw_candles(ax, x, O, H, L, C, yr)

    idx = sig_marker_indices(sig)
    for k2, i in enumerate(idx):
        is_last = (k2 == len(idx) - 1)
        draw_arrow(ax, x[i], L[i] - yr * 0.028, RED if is_last else YELLOW,
                   size=180 if is_last else 76)

    draw_price_guides(ax, C[-1], ctx["C"][-2] if n >= 2 else None, yr)

    add_title(fig, ctx, "riemann_sig1")
    add_legend(fig, [
        legend_line("FZ (eavg7·0.58 + eavg13·0.42)", YELLOW, lw=1.9),
        legend_line("SZ (eavg23·0.53 + eavg29·0.47)", PURPLE, lw=1.6),
        legend_line("Bot (SZ − ATR29×0.608 최저, CrossDown 리셋)", GREEN, lw=2.1),
        legend_line("리만 신호1_바닥변곡 ▲", YELLOW, ls="None", marker="^", lw=0),
        legend_line("최근 신호 ▲", RED, ls="None", marker="^", lw=0),
    ], ncol=5)

    foot = ("종가 %s (%+.2f%%) · FZ %s / SZ %s / Bot %s · FZ−Bot %+.1f%% · St %d · Lch %d"
            % (format(C[-1], ",.0f"), chg_pct(ctx), format(FZ[-1], ",.0f"), format(SZ[-1], ",.0f"),
               format(Bot[-1], ",.0f"), (FZ[-1] / Bot[-1] - 1) * 100 if Bot[-1] else 0.0,
               ind["St"][-1], ind["Lch"][-1]))
    if idx:
        foot += "\n최근 리만 신호1_바닥변곡: %s (%s)" % (
            fmt_date(ctx["dates"][start + idx[-1]]), "오늘 ▲" if sig[-1] else "이전 봉")
    else:
        foot += "\n표시 구간 내 리만 신호1_바닥변곡 신호 없음"
    add_footer(fig, foot)
    fig.savefig(out_path, facecolor=BG, bbox_inches=None)
    plt.close(fig)


def main():
    ap = argparse.ArgumentParser(description="13대 검색식 종목 차트 PNG 렌더러")
    ap.add_argument("--code", required=True, help="종목코드 (예: 028260)")
    ap.add_argument("--signal", required=True, choices=list(SIGNALS.keys()))
    ap.add_argument("--out", required=True, help="출력 PNG 경로")
    ap.add_argument("--bars", type=int, default=150, help="표시할 봉 수 (기본 150)")
    ap.add_argument("--state-dir", default=DEFAULT_STATE_DIR)
    args = ap.parse_args()

    font = setup_font()
    if not font:
        print("[render_chart] 경고: 한글 폰트를 찾지 못했습니다.", file=sys.stderr)

    ctx = build_context(args.code, args.signal, args.state_dir, args.bars)

    if args.signal == "cm":
        ind = calc_cm(ctx)
        renderer = render_cm
    elif args.signal == "riemann":
        ind = calc_riemann(ctx)
        renderer = render_riemann
    elif args.signal == "pro":
        ind = calc_pro(ctx)
        renderer = render_pro
    elif args.signal == "super_blue":
        ind = calc_super_blue(ctx)
        renderer = render_super_blue
    elif args.signal == "super_conv":
        ind = calc_super_conv(ctx)
        renderer = render_super_conv
    elif args.signal == "super_base":
        ind = calc_super_base(ctx)
        renderer = render_super_base
    elif args.signal == "larry":
        ind = calc_larry(ctx)
        renderer = render_larry
    elif args.signal == "new_month":
        ind = calc_new_month(ctx)
        renderer = render_new_month
    elif args.signal == "turtle":
        ind = calc_turtle(ctx)
        renderer = render_turtle
    elif args.signal == "ichimoku4":
        ind = calc_ichimoku4(ctx)
        renderer = render_ichimoku4
    elif args.signal == "ichimoku_yang":
        ind = calc_ichimoku_yang(ctx)
        renderer = render_ichimoku_yang
    elif args.signal == "riemann_sig1":
        ind = calc_riemann_sig1(ctx)
        renderer = render_riemann_sig1
    else:
        ind = calc_bowl(ctx)
        renderer = render_bowl

    out = os.path.abspath(args.out)
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    renderer(ctx, ind, out, args)
    print("[render_chart] %s %s(%s) · %s · %d봉(기준 %s) → %s"
          % (args.signal, ctx["name"], ctx["code"], SIGNALS[args.signal], ctx["bars"],
             fmt_date(ctx["dates"][-1]), out))


if __name__ == "__main__":
    main()
