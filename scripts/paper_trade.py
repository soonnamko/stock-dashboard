#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""모의(가상) 자동매매 — 실제 증권사 주문은 절대 넣지 않습니다.

- docs/paper_trade.json 한 파일에 설정·보유·매도 기록을 저장합니다.
- docs/data.json 의 최신 시세(quotes)와 오늘 포착 신호(signals)만으로 가상 매수·매도를 계산합니다.
- 집 노트북(local_server.py)에서는 /api/paper/* 로 조작하고, GitHub Actions(scan.py)는
  스캔 직후 설정이 '켜짐'일 때 이 모듈을 자동 실행해 docs/paper_trade.json 을 갱신합니다.
- GitHub Pages(정적 웹)에서는 브라우저가 같은 규칙을 JavaScript 로 계산해 localStorage 에 저장합니다.
  (두 계산 규칙은 최대한 같게 맞춰 두었습니다.)

규칙
  * 같은 종목은 하루에 한 번만 가상 매수 (이미 보유 중이면 중복 매수 안 함)
  * 현금이 부족하면 매수 생략, 최대 보유 종목 수를 넘으면 매수 생략
  * 평가손익률이 익절 % 이상이면 '익절', -손절 % 이하이면 '손절' 로 가상 매도
  * 수수료·세금·슬리피지는 반영하지 않음

사용 예
    python3 scripts/paper_trade.py status
    python3 scripts/paper_trade.py run --force
    python3 scripts/paper_trade.py reset
"""
import argparse
import json
import os
import sys
from datetime import datetime, timezone, timedelta

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(SCRIPT_DIR)
DOCS = os.path.join(ROOT, "docs")
DATA_JSON = os.path.join(DOCS, "data.json")
PAPER_JSON = os.path.join(DOCS, "paper_trade.json")

KST = timezone(timedelta(hours=9))

# 13대 검색식 키 (scan.py LABELS 와 같은 순서·키)
SIGNAL_IDS = [
    "cm", "bowl", "riemann", "pro", "super_blue", "super_conv", "super_base",
    "larry", "new_month", "turtle", "ichimoku4", "ichimoku_yang", "riemann_sig1",
]

DEFAULT_CONFIG = {
    "enabled": False,
    "signal": "all",           # "all" 또는 SIGNAL_IDS 중 하나
    "buy_amount": 1000000,     # 종목당 매수금액(원)
    "max_holdings": 10,        # 최대 보유 종목 수
    "take_profit": 5.0,        # 익절 %
    "stop_loss": 3.0,          # 손절 %
    "initial_cash": 10000000,  # 초기 자금(원)
}

# 자동 실행 시간대 (평일 08:00~20:00 KST) — 화면 안내 문구와 동일
AUTO_START_HM = 800
AUTO_END_HM = 2000


# ------------------------------------------------------------------ helpers
def now_kst():
    return datetime.now(KST)


def _iso(dt):
    return dt.isoformat(timespec="seconds")


def _to_int(v, default):
    try:
        f = float(str(v).replace(",", "").strip())
        if f != f:  # NaN
            return default
        return int(round(f))
    except Exception:
        return default


def _to_float(v, default):
    try:
        f = float(str(v).replace(",", "").strip())
        if f != f:
            return default
        return f
    except Exception:
        return default


def in_auto_window(dt):
    """평일 08:00~20:00 KST 이면 True."""
    if dt.weekday() >= 5:
        return False
    hm = dt.hour * 100 + dt.minute
    return AUTO_START_HM <= hm <= AUTO_END_HM


# ------------------------------------------------------------------ state / config
def default_state():
    cfg = dict(DEFAULT_CONFIG)
    return {
        "version": 1,
        "updated_at": None,
        "config": cfg,
        "cash": int(cfg["initial_cash"]),
        "positions": [],
        "trades": [],
        "bought_today": {},
        "last_run": None,
    }


def normalize_config(raw, base=None):
    cfg = dict(DEFAULT_CONFIG)
    if isinstance(base, dict):
        cfg.update({k: v for k, v in base.items() if k in DEFAULT_CONFIG})
    if isinstance(raw, dict):
        for k in DEFAULT_CONFIG:
            if k in raw and raw[k] is not None:
                cfg[k] = raw[k]

    out = dict(DEFAULT_CONFIG)
    out["enabled"] = bool(cfg.get("enabled"))
    sig = str(cfg.get("signal") or "all")
    out["signal"] = sig if (sig == "all" or sig in SIGNAL_IDS) else "all"
    out["buy_amount"] = max(100000, min(1000000000, _to_int(cfg.get("buy_amount"), DEFAULT_CONFIG["buy_amount"])))
    out["max_holdings"] = max(1, min(200, _to_int(cfg.get("max_holdings"), DEFAULT_CONFIG["max_holdings"])))
    out["take_profit"] = max(0.1, min(100.0, _to_float(cfg.get("take_profit"), DEFAULT_CONFIG["take_profit"])))
    out["stop_loss"] = max(0.1, min(100.0, _to_float(cfg.get("stop_loss"), DEFAULT_CONFIG["stop_loss"])))
    out["initial_cash"] = max(100000, min(10000000000, _to_int(cfg.get("initial_cash"), DEFAULT_CONFIG["initial_cash"])))
    return out


def normalize_state(raw):
    st = default_state()
    if not isinstance(raw, dict):
        return st
    cfg = normalize_config(raw.get("config"), None)
    st["config"] = cfg
    cash = raw.get("cash")
    st["cash"] = int(round(_to_float(cash, cfg["initial_cash"]))) if cash is not None else int(cfg["initial_cash"])
    positions = []
    for p in (raw.get("positions") or []):
        if not isinstance(p, dict) or not p.get("code"):
            continue
        code = str(p.get("code")).zfill(6) if str(p.get("code")).isdigit() else str(p.get("code"))
        buy = _to_int(p.get("buy_price"), 0)
        qty = _to_int(p.get("qty"), 0)
        amount = _to_int(p.get("amount"), buy * qty)
        if buy <= 0 or qty <= 0:
            continue
        positions.append({
            "code": code,
            "name": str(p.get("name") or code),
            "signal": str(p.get("signal") or ""),
            "buy_price": buy,
            "qty": qty,
            "amount": amount,
            "bought_at": str(p.get("bought_at") or ""),
        })
    st["positions"] = positions
    trades = []
    for t in (raw.get("trades") or []):
        if isinstance(t, dict) and t.get("code"):
            trades.append(t)
    st["trades"] = trades[-500:]
    bt = raw.get("bought_today")
    st["bought_today"] = bt if isinstance(bt, dict) else {}
    st["last_run"] = raw.get("last_run") if isinstance(raw.get("last_run"), dict) else None
    st["updated_at"] = raw.get("updated_at") if raw.get("updated_at") else None
    return st


def load_state(path=PAPER_JSON):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return normalize_state(json.load(f))
    except Exception:
        return default_state()


def save_state(state, path=PAPER_JSON):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, path)


def load_market_data(path=DATA_JSON):
    try:
        with open(path, "r", encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else None
    except Exception:
        return None


def apply_config(state, patch, now=None):
    """설정 저장. 초기 자금이 바뀌면 현금도 그 차이만큼 조정합니다(기존 기록 보존)."""
    now = now or now_kst()
    old_initial = _to_int((state.get("config") or {}).get("initial_cash"), DEFAULT_CONFIG["initial_cash"])
    cfg = normalize_config(patch, state.get("config"))
    if cfg["initial_cash"] != old_initial:
        state["cash"] = int(round(_to_float(state.get("cash"), old_initial))) + (cfg["initial_cash"] - old_initial)
    state["config"] = cfg
    state["updated_at"] = _iso(now)
    return state


def reset_state(state, now=None):
    """기록 초기화 — 설정(config)은 그대로 두고 보유·매도·현금만 초기화."""
    now = now or now_kst()
    cfg = normalize_config((state or {}).get("config"), None)
    st = default_state()
    st["config"] = cfg
    st["cash"] = int(cfg["initial_cash"])
    st["updated_at"] = _iso(now)
    return st


# ------------------------------------------------------------------ market view
def price_map(data, state):
    """종목코드 → 현재가(원). 오늘 신호의 종가(p)를 기본으로, quotes 스냅숏이 있으면 우선."""
    pm = {}
    sig_date = {}
    data = data or {}
    for s in (data.get("signals") or []):
        c = s.get("c") or s.get("code")
        p = s.get("p") if s.get("p") not in (None, "") else s.get("close")
        d = str(s.get("d") or s.get("date") or "")
        p = _to_float(p, 0)
        if c and p > 0:
            if c not in pm or d >= sig_date.get(c, ""):
                pm[c] = p
                sig_date[c] = d
    for c, q in ((data.get("quotes") or {}) if isinstance(data.get("quotes"), dict) else {}).items():
        if not isinstance(q, dict):
            continue
        p = _to_float(q.get("price"), 0)
        if c and p > 0:
            pm[c] = p
    for pos in (state.get("positions") or []):
        c = pos.get("code")
        if c and c not in pm:
            pm[c] = float(pos.get("buy_price") or 0)
    return pm


def _name_of(data, code, fallback=""):
    data = data or {}
    q = (data.get("quotes") or {}).get(code) if isinstance(data.get("quotes"), dict) else None
    if isinstance(q, dict) and q.get("name"):
        return str(q.get("name"))
    n = (data.get("names") or {}).get(code) if isinstance(data.get("names"), dict) else None
    if n:
        return str(n)
    return fallback or code


def _sell_position(state, pos, sell_price, reason, now_iso):
    qty = _to_int(pos.get("qty"), 0)
    amount = _to_int(pos.get("amount"), _to_int(pos.get("buy_price"), 0) * qty)
    sell_price = int(round(sell_price))
    sell_amount = sell_price * qty
    pnl = sell_amount - amount
    buy_price = _to_int(pos.get("buy_price"), 0)
    trade = {
        "code": pos.get("code"),
        "name": pos.get("name"),
        "signal": pos.get("signal") or "",
        "buy_price": buy_price,
        "qty": qty,
        "amount": amount,
        "bought_at": pos.get("bought_at") or "",
        "sell_price": sell_price,
        "sell_amount": sell_amount,
        "sell_pct": round((sell_price - buy_price) / buy_price * 100, 2) if buy_price else 0.0,
        "pnl": pnl,
        "pnl_pct": round(pnl / amount * 100, 2) if amount else 0.0,
        "reason": reason,
        "sold_at": now_iso,
    }
    state["trades"].append(trade)
    state["cash"] = int(round(_to_float(state.get("cash"), 0))) + sell_amount
    return trade


def run_once(state, data, now=None):
    """1회 실행: 익절·손절 평가 → 가상 매도 → 오늘 검색식 신호 가상 매수."""
    now = now or now_kst()
    now_iso = _iso(now)
    today = now.strftime("%Y-%m-%d")
    cfg = normalize_config(state.get("config"), None)
    state["config"] = cfg
    data = data or {}
    prices = price_map(data, state)
    tp = float(cfg["take_profit"])
    sl = float(cfg["stop_loss"])

    sold_codes = []
    kept = []
    for pos in list(state.get("positions") or []):
        code = pos.get("code")
        buy = _to_float(pos.get("buy_price"), 0)
        cur = _to_float(prices.get(code), buy) or buy
        pct = ((cur - buy) / buy * 100) if buy else 0.0
        reason = None
        if pct >= tp - 1e-9:
            reason = "익절"
        elif pct <= -sl + 1e-9:
            reason = "손절"
        if reason:
            _sell_position(state, pos, cur, reason, now_iso)
            sold_codes.append(code)
        else:
            kept.append(pos)
    state["positions"] = kept

    bought_codes = []
    sig_date = data.get("watch_date") or ((data.get("dates") or [today])[0] if data.get("dates") else today)
    signals = []
    for s in (data.get("signals") or []):
        d = str(s.get("d") or s.get("date") or "")
        if d != sig_date:
            continue
        sig = s.get("s") or s.get("signal") or ""
        if cfg["signal"] != "all" and sig != cfg["signal"]:
            continue
        signals.append((s.get("c") or s.get("code"), sig))

    bt = state.get("bought_today")
    if not isinstance(bt, dict):
        bt = {}
    state["bought_today"] = bt
    bought_list = bt.get(today)
    if not isinstance(bought_list, list):
        bought_list = []
    bt[today] = bought_list
    bought_set = set(bought_list)
    held = set(p.get("code") for p in state["positions"])
    seen = set()
    max_hold = int(cfg["max_holdings"])
    buy_budget = int(cfg["buy_amount"])
    cash = int(round(_to_float(state.get("cash"), 0)))

    for code, sig in signals:
        if not code or code in seen:
            continue
        seen.add(code)
        if len(state["positions"]) >= max_hold:
            break
        if code in held or code in bought_set:
            continue
        price = int(round(_to_float(prices.get(code), 0)))
        if price <= 0:
            continue
        qty = buy_budget // price
        if qty < 1:
            continue
        amount = qty * price
        if cash < amount:
            continue
        cash -= amount
        state["positions"].append({
            "code": code,
            "name": _name_of(data, code),
            "signal": sig,
            "buy_price": price,
            "qty": qty,
            "amount": amount,
            "bought_at": now_iso,
        })
        bought_list.append(code)
        bought_set.add(code)
        held.add(code)
        bought_codes.append(code)
    state["cash"] = cash

    # bought_today 는 최근 7일치만 유지
    cutoff = (now - timedelta(days=7)).strftime("%Y-%m-%d")
    for k in list(bt.keys()):
        if str(k) < cutoff:
            bt.pop(k, None)

    state["last_run"] = {
        "at": now_iso,
        "bought": len(bought_codes),
        "sold": len(sold_codes),
        "bought_codes": bought_codes,
        "sold_codes": sold_codes,
    }
    state["updated_at"] = now_iso
    return {"bought": len(bought_codes), "sold": len(sold_codes),
            "bought_codes": bought_codes, "sold_codes": sold_codes}


def manual_sell(state, data, code, now=None, price=None):
    """수동 가상 매도. 보유 중인 종목이 아니면 False."""
    now = now or now_kst()
    code = str(code or "").zfill(6) if str(code or "").isdigit() else str(code or "")
    positions = state.get("positions") or []
    idx = -1
    for i, p in enumerate(positions):
        if p.get("code") == code:
            idx = i
            break
    if idx < 0:
        return False
    pos = positions[idx]
    cur = _to_float(price, 0) if price is not None else 0
    if cur <= 0:
        cur = _to_float(price_map(data, state).get(code), _to_float(pos.get("buy_price"), 0))
    _sell_position(state, pos, cur, "수동", _iso(now))
    positions.pop(idx)
    state["positions"] = positions
    state["updated_at"] = _iso(now)
    return True


def auto_run_from_payload(data, now=None, path=PAPER_JSON):
    """scan.py 가 스캔 직후 호출. 켜져 있고 평일 08:00~20:00 이면 1회 실행 후 저장."""
    now = now or now_kst()
    state = load_state(path)
    if not state["config"].get("enabled"):
        return None
    if not in_auto_window(now):
        return None
    res = run_once(state, data, now)
    save_state(state, path)
    return res


def summary(state, data=None):
    """현재 상태 요약(CLI 표시·검증용)."""
    prices = price_map(data or {}, state)
    holdings_value = 0
    unrealized = 0
    rows = []
    for p in state.get("positions") or []:
        cur = int(round(_to_float(prices.get(p["code"]), p["buy_price"])))
        value = cur * int(p["qty"])
        pnl = value - int(p["amount"])
        pct = (pnl / p["amount"] * 100) if p["amount"] else 0.0
        holdings_value += value
        unrealized += pnl
        rows.append({"code": p["code"], "name": p.get("name"), "cur": cur, "value": value,
                     "pnl": pnl, "pct": round(pct, 2), "qty": p["qty"], "buy_price": p["buy_price"]})
    realized = sum(int(t.get("pnl") or 0) for t in (state.get("trades") or []))
    initial = int(state["config"]["initial_cash"])
    cash = int(round(_to_float(state.get("cash"), 0)))
    total = cash + holdings_value
    total_pnl = total - initial
    return {
        "total": total, "total_pnl": total_pnl,
        "total_pct": round(total_pnl / initial * 100, 2) if initial else 0.0,
        "cash": cash, "holdings_value": holdings_value,
        "realized": realized, "trade_count": len(state.get("trades") or []),
        "unrealized": unrealized, "pos_count": len(state.get("positions") or []),
        "rows": rows, "initial": initial,
    }


# ------------------------------------------------------------------ CLI
def main():
    ap = argparse.ArgumentParser(description="모의(가상) 자동매매 — 실제 주문 없음")
    sub = ap.add_subparsers(dest="cmd")

    p_run = sub.add_parser("run", help="지금 1회 실행")
    p_run.add_argument("--force", action="store_true", help="켜짐/시간대와 관계없이 강제 실행")
    p_run.add_argument("--data", default=DATA_JSON, help="data.json 경로")
    p_run.add_argument("--file", default=PAPER_JSON, help="paper_trade.json 경로")

    p_status = sub.add_parser("status", help="현재 상태 보기")
    p_status.add_argument("--data", default=DATA_JSON)
    p_status.add_argument("--file", default=PAPER_JSON)

    p_reset = sub.add_parser("reset", help="기록 초기화(설정 유지)")
    p_reset.add_argument("--file", default=PAPER_JSON)

    args = ap.parse_args()
    if args.cmd == "run":
        state = load_state(args.file)
        if not args.force:
            if not state["config"].get("enabled"):
                print("자동매매가 꺼져 있습니다. (--force 로 강제 실행)")
                return 0
            if not in_auto_window(now_kst()):
                print("자동 실행 시간대(평일 08:00~20:00 KST)가 아닙니다.")
                return 0
        data = load_market_data(args.data)
        if data is None:
            print("data.json 을 읽지 못했습니다: %s" % args.data, file=sys.stderr)
            return 1
        res = run_once(state, data, now_kst())
        save_state(state, args.file)
        s = summary(state, data)
        print("가상 매수 %d종목, 가상 매도 %d종목 · 총 평가금액 %s원 (%+.2f%%) · 보유 %d종목"
              % (res["bought"], res["sold"], format(s["total"], ","), s["total_pct"], s["pos_count"]))
        return 0
    if args.cmd == "status":
        state = load_state(args.file)
        data = load_market_data(args.data) or {}
        s = summary(state, data)
        cfg = state["config"]
        print("자동매매: %s · 검색식: %s" % ("켜짐" if cfg["enabled"] else "꺼짐", cfg["signal"]))
        print("총 평가금액 %s원 (%+.2f%%) · 현금 %s원 · 보유 평가 %s원"
              % (format(s["total"], ","), s["total_pct"], format(s["cash"], ","), format(s["holdings_value"], ",")))
        print("실현손익 %s원(매도 %d건) · 보유 평가손익 %s원(보유 %d종목)"
              % (format(s["realized"], ","), s["trade_count"], format(s["unrealized"], ","), s["pos_count"]))
        for r in s["rows"]:
            print("  %s(%s) %d주 · 매수 %s원 → 현재 %s원 · 평가손익 %s원 (%+.2f%%)"
                  % (r["name"], r["code"], r["qty"], format(r["buy_price"], ","), format(r["cur"], ","),
                     format(r["pnl"], ","), r["pct"]))
        return 0
    if args.cmd == "reset":
        state = reset_state(load_state(args.file), now_kst())
        save_state(state, args.file)
        print("가상 매매 기록을 초기화했습니다. (설정은 유지)")
        return 0
    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
