#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""집 노트북(Windows/mac/Linux)에서 13대 검색식 대시보드를 바로 쓰는 로컬 서버.

- docs/ 폴더를 http://localhost:8000 에서 그대로 서빙하고 브라우저를 자동으로 엽니다.
- 백그라운드 스레드가 scripts/scan.py 를 평일 장중(09:00~15:35 KST) 5분 간격으로 실행해
  docs/data.json 과 docs/charts/ 를 갱신합니다. (피클 크레딧 0)
- 텔레그램 알림을 받고 싶으면 이 폴더의 `.env` 파일이나 환경변수에
  TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID 를 넣어 두면 scan.py 가 자동으로 발송합니다.
  (토큰을 코드에 적지 마세요 — .env 는 .gitignore 로 GitHub 에 올라가지 않게 해 두었습니다.)

사용 예
    python start_local.bat                 (Windows 더블클릭)
    python3 scripts/local_server.py
    python3 scripts/local_server.py --scan-now     # 켜자마자 1회 즉시 스캔
    python3 scripts/local_server.py --port 8080 --no-browser
"""
import argparse
import functools
import os
import sys
import threading
import time
import webbrowser
from datetime import datetime
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(SCRIPT_DIR)
DOCS = os.path.join(ROOT, "docs")
SCAN = os.path.join(SCRIPT_DIR, "scan.py")
ENV_FILE = os.path.join(ROOT, ".env")

try:
    from zoneinfo import ZoneInfo
    KST = ZoneInfo("Asia/Seoul")
except Exception:  # 아주 오래된 파이썬
    from datetime import timedelta, timezone
    KST = timezone(timedelta(hours=9))


def load_dotenv(path):
    """아주 단순한 .env 로더 (KEY=VALUE 한 줄씩, 따옴표 제거)."""
    if not os.path.exists(path):
        return
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                k = k.strip()
                v = v.strip().strip('"').strip("'")
                if k and v and k not in os.environ:
                    os.environ[k] = v
    except Exception as e:
        print("[.env] 읽기 실패: %s" % e)


def now_kst():
    return datetime.now(KST)


def in_market_hours(dt):
    """평일 09:00~15:35 KST 이면 True."""
    if dt.weekday() >= 5:
        return False
    hm = dt.hour * 100 + dt.minute
    return 900 <= hm <= 1535


def run_scan(force=True, quiet=False):
    """scan.py 를 실행한다. force=True 면 14:00~15:20 휴지 구간에서도 계산(0크레딧이라 괜찮음)."""
    import subprocess
    cmd = [sys.executable, SCAN]
    if force:
        cmd.append("--force")
    t0 = time.time()
    try:
        r = subprocess.run(cmd, cwd=ROOT, timeout=600, capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
        out = (r.stdout or "").strip()
        err = (r.stderr or "").strip()
        stamp = now_kst().strftime("%H:%M:%S")
        if out:
            print("[%s] %s" % (stamp, out.splitlines()[-1]))
        if r.returncode not in (0,) and err:
            print("[%s] 스캔 오류: %s" % (stamp, err.splitlines()[-1]))
        elif not quiet and err:
            print("[%s] 참고: %s" % (stamp, err.splitlines()[-1]))
        return r.returncode
    except Exception as e:
        print("[스캔 실패] %s" % e)
        return 1


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass  # 콘솔을 지저분하게 하지 않기 위해 접속 로그는 생략

    def end_headers(self):
        # data.json 이 브라우저에 오래 캐시되지 않도록
        if self.path.split("?")[0].endswith("data.json"):
            self.send_header("Cache-Control", "no-store, max-age=0")
        super().end_headers()


def data_age_sec():
    """docs/data.json 의 updated_at 이 지금으로부터 몇 초 전인지 (없으면 아주 오래된 것으로)."""
    import json
    try:
        with open(os.path.join(DOCS, "data.json"), "r", encoding="utf-8") as f:
            d = json.load(f)
        iso = d.get("updated_at") or ""
        if not iso:
            return 10 ** 9
        dt = datetime.fromisoformat(iso)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=KST)
        return max(0.0, time.time() - dt.timestamp())
    except Exception:
        return 10 ** 9


def scan_loop(stop_event, interval_sec, initial_scan):
    """백그라운드 스캔 루프: 평일 장중이면 interval 간격으로 scan.py 실행."""
    if initial_scan:
        print("[자동 스캔] 시작하자마자 1회 스캔합니다…")
        run_scan(force=True)
    elif in_market_hours(now_kst()) and data_age_sec() > 600:
        # 화면이 10분 넘게 오래됐으면 시작 직후 한 번 갱신
        print("[자동 스캔] 화면 데이터가 오래되어 바로 1회 갱신합니다…")
        run_scan(force=True)
    last_run = time.time()
    was_open = in_market_hours(now_kst())
    while not stop_event.is_set():
        time.sleep(5)
        dt = now_kst()
        is_open = in_market_hours(dt)
        if is_open and not was_open:
            # 장 시작을 감지하면 곧바로 한 번
            last_run = 0
        was_open = is_open
        if not is_open:
            continue
        if time.time() - last_run >= interval_sec:
            run_scan(force=True)
            last_run = time.time()


def main():
    ap = argparse.ArgumentParser(description="로컬 13대 검색식 대시보드 서버")
    ap.add_argument("--port", type=int, default=8000, help="포트 (기본 8000)")
    ap.add_argument("--host", default="127.0.0.1", help="바인딩 주소 (기본 localhost)")
    ap.add_argument("--interval", type=int, default=300, help="자동 스캔 간격(초), 기본 300=5분")
    ap.add_argument("--scan-now", action="store_true", help="서버를 켜자마자 1회 즉시 스캔")
    ap.add_argument("--no-scan", action="store_true", help="백그라운드 자동 스캔 끄기 (화면만 보기)")
    ap.add_argument("--no-browser", action="store_true", help="브라우저 자동 열기 끄기")
    args = ap.parse_args()

    load_dotenv(ENV_FILE)
    if not os.path.exists(os.path.join(DOCS, "index.html")):
        print("docs/index.html 이 없습니다 — 압축을 올바르게 풀었는지 확인해 주세요.")
        return 1

    # 포트가 사용 중이면 다음 포트로
    port = args.port
    httpd = None
    for p in range(port, port + 10):
        try:
            handler = functools.partial(QuietHandler, directory=DOCS)
            httpd = ThreadingHTTPServer((args.host, p), handler)
            port = p
            break
        except OSError:
            continue
    if httpd is None:
        print("서버를 열 포트를 찾지 못했습니다 (%d~%d 모두 사용 중)" % (args.port, args.port + 9))
        return 1

    url = "http://localhost:%d/" % port
    print("=" * 62)
    print("  13대 검색식 대시보드 (로컬 서버 · 피클 크레딧 0)")
    print("  주소: %s" % url)
    print("  종료: 이 창에서 Ctrl+C  (또는 창 닫기)")
    print("  자동 스캔: %s" % ("꺼짐" if args.no_scan else "평일 09:00~15:35 KST, %d초 간격" % args.interval))
    print("  텔레그램: %s" % ("설정됨 (.env/환경변수)" if (os.environ.get("TELEGRAM_BOT_TOKEN") and os.environ.get("TELEGRAM_CHAT_ID")) else "미설정 (선택)"))
    print("=" * 62)

    stop_event = threading.Event()
    if not args.no_scan:
        t = threading.Thread(target=scan_loop, args=(stop_event, max(60, args.interval), args.scan_now), daemon=True)
        t.start()

    if not args.no_browser:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n종료합니다.")
    finally:
        stop_event.set()
        try:
            httpd.server_close()
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
