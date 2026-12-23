# 📊 13대 검색식 대시보드 — 무료 웹 + 집 노트북 패키지

순남 님이 쓰는 **내 주식 대시보드(13대 검색식 포착)** 를 **피클 크레딧 0**으로 돌리기 위한 완성 파일 묶음입니다.
두 가지 방법 중 편한 쪽을 고르면 됩니다. (둘 다 같은 `scripts/scan.py` 를 씁니다.)

| | 💻 집 노트북(Windows) | 🌐 GitHub 무료 웹 |
|---|---|---|
| 여는 방법 | `start_local.bat` 더블클릭 → `http://localhost:8000` | `https://<아이디>.github.io/<저장소이름>/` |
| 켜져 있어야 하는 것 | 노트북이 켜져 있어야 함 | 아무것도 필요 없음 (GitHub가 24시간 자동) |
| 갱신 주기 | 5분 (평일 09:00~15:35 KST) | 15분 (평일 09:05~15:50 KST) |
| 텔레그램 알림 | `.env` 파일 (선택) | GitHub Secrets (선택) |
| 비용 | 0원 | 0원 (공개 저장소) |

> ⚠️ 이 폴더에는 **비밀값(토큰·비밀번호)이 전혀 들어 있지 않습니다.** 텔레그램 토큰은 절대 코드·배치파일·README 에 적지 말고,
> `.env` 파일(로컬) 또는 GitHub Secrets(웹)에만 넣어 주세요. `.env` 는 `.gitignore` 에 들어 있어 GitHub 로 올라가지 않습니다.

---

## 💻 1. 집 노트북(Windows)에서 바로 쓰기

노트북이 켜져 있는 동안은 **실시간 검색(5분 간격)** 으로 쓸 수 있습니다. 피클 크레딧은 0입니다.

### 준비물
- Windows 노트북 + 인터넷 연결
- **파이썬(Python) 3.10 이상** — 없으면 한 번만 설치하면 됩니다

### 설치 순서 (한 번만)
1. **파이썬 설치**: <https://www.python.org/downloads/> → 노란색 **Download Python 3.x** 버튼
   - 설치 첫 화면에서 **`Add python.exe to PATH`** 를 꼭 체크 → **Install Now**
2. **압축 풀기**: `work-github-dashboard.zip` 을 마우스 오른쪽 → **압축 풀기** (예: `C:\stock-dashboard`)
   - 폴더 안에 `start_local.bat` 이 보이면 맞게 푼 것입니다.
3. **`start_local.bat` 더블클릭**
   - 처음 한 번은 필요한 패키지(`requirements.txt`)를 자동으로 설치하느라 1~3분 걸릴 수 있어요.
   - 창이 검게 뜨고 설치가 끝나면 브라우저가 **자동으로** `http://localhost:8000` 을 엽니다. 안 열리면 주소를 직접 입력하세요.
4. **끄기**: 검은 명령 창을 닫거나 창에서 `Ctrl+C`

### 처음 켜도 화면이 비어 있지 않아요
`docs/data.json` 에 오늘(2026-12-23) 13대 검색식 포착 결과가 **시드**로 들어 있어서, 올리자마자/켜자마자 바로 오늘 포착 목록과 차트가 보입니다.
그 뒤로는 5분마다 새 결과로 바뀝니다.

### 옵션 (명령 창에 직접 입력하거나 `start_local.bat --옵션`)
| 옵션 | 하는 일 |
|---|---|
| `--scan-now` | 서버를 켜자마자 바로 1회 스캔 (장이 열려 있을 때) |
| `--no-scan` | 자동 스캔 없이 화면만 보기 |
| `--port 8080` | 8000 말고 다른 포트로 열기 (이미 다른 프로그램이 8000을 쓰면 자동으로 다음 포트 사용) |
| `--no-browser` | 브라우저 자동 열기 끄기 |

### 텔레그램 알림도 받고 싶다면 (선택)
1. 압축을 푼 폴더에서 메모장으로 **`.env`** 라는 파일을 새로 만듭니다 (확장자까지 `.env`).
2. 아래 두 줄을 넣고 저장합니다. (`=` 앞뒤 공백 없이, 실제 값은 본인 것)
   ```
   TELEGRAM_BOT_TOKEN=여기에_봇_토큰
   TELEGRAM_CHAT_ID=여기에_숫자_chat_id
   ```
3. `start_local.bat` 을 다시 실행하면 됩니다.
   - 봇 토큰은 텔레그램 **@BotFather** 에서 받은 값, chat_id(방 번호)는 기존에 쓰던 숫자입니다.
   - 환경변수로 넣어도 됩니다. (Windows 명령 창: `setx TELEGRAM_BOT_TOKEN "..."` / `setx TELEGRAM_CHAT_ID "..."`)
   - 두 값이 없으면 알림만 건너뛰고 대시보드는 정상 동작합니다.

### 노트북에서 이렇게 동작합니다
- `scripts/local_server.py` 가 `docs/` 폴더를 `http://localhost:8000` 에서 서빙하고 브라우저를 엽니다.
- 백그라운드 스레드가 **평일 09:00~15:35 KST 5분 간격**으로 `scripts/scan.py` 를 실행해 `docs/data.json`, `docs/charts/*.png` 를 갱신합니다.
- 장 시간이 아니거나 주말·휴장일이면 새 스캔은 총 건너뛰고, 마지막으로 갱신된 화면을 그대로 보여 줍니다.
- 화면 오른쪽 위 **새로고침** 버튼을 누르면 즉시 최신 `data.json` 을 다시 읽습니다.

---

## 🌐 2. GitHub에 올려서 폰·PC 어디서든 쓰기

노트북을 꺼 두어도 **GitHub Actions** 가 평일 장중에 15분 간격으로 스캔하고, **GitHub Pages** 가 화면을 0.5초 만에 띄웁니다.

### 준비물
- GitHub 계정 (무료): <https://github.com/signup>
- (권장) **GitHub Desktop** 앱: <https://desktop.github.com> — 웹에서 파일 올리기보다 폴더째 올리기가 편합니다

### 순서
1. **저장소(Repository) 만들기**
   - github.com 오른쪽 위 **+ → New repository**
   - Repository name: 예) `stock-dashboard`
   - **Public(공개)** 선택 ← GitHub Pages 무료는 공개 저장소에서만 켜집니다
   - **Create repository**
2. **파일 올리기** (아래 둘 중 하나)
   - **방법 A — github.com 웹에서**: 저장소 화면 → **Add file → Upload files** → 압축을 푼 폴더 안의 **모든 파일·폴더**를 끌어다 놓기 → **Commit changes**
     - ⚠️ `.github` 폴더(숨김 폴더)가 빠지면 Actions 가 돌지 않습니다. 꼭 포함하세요.
     - ⚠️ 파일 하나 25MB 제한이 있습니다. `state/bars_base.json.gz` 가 약 16MB 라 웹에서도 올라가지만, 오래 걸리거나 실패하면 **방법 B** 를 쓰세요.
   - **방법 B — GitHub Desktop(추천)**: 앱 실행 → **File → Add local repository…** → 압축 푼 폴더 선택 → **Publish repository** (Public 체크)
3. **GitHub Pages 켜기**
   - 저장소 → **Settings → Pages**
   - Source: **Deploy from a branch** / Branch: **main** / 폴더: **`/docs`** → **Save**
   - 1~2분 뒤 주소가 나옵니다: `https://<아이디>.github.io/<저장소이름>/`
4. **첫 화면 확인** — 올리자마자 오늘(2026-12-23) 13대 검색식 포착 결과가 보입니다. (시드 데이터)
5. **자동 스캔 확인·수동 실행**
   - 저장소 → **Actions** 탭 → 왼쪽 **"13대 검색식 자동 스캔"** → **Run workflow** (지금 한 번 실행)
   - 평일 09:05~15:50(KST) 에 15분 간격으로 자동 실행되고, 결과를 `docs/`·`state/` 에 **자동 커밋**합니다.
   - 자동 커밋 권한 확인: **Settings → Actions → General → Workflow permissions** 가 **Read and write permissions** 인지 봐 주세요. (읽기 전용이면 바꿔 주세요.)
   - 스캔이 끝나면 Pages 화면도 몇 분 안에 새 내용으로 바뀝니다. (스크립트가 14:00~15:20 과 휴장일, 장외 시간은 스스로 건너뜁니다.)
6. **(선택) 텔레그램 알림 받기**
   - **Settings → Secrets and variables → Actions → New repository secret**
   - Name: `TELEGRAM_BOT_TOKEN` · Secret: 봇 토큰(@BotFather)
   - Name: `TELEGRAM_CHAT_ID` · Secret: 숫자 chat_id
   - 등록하지 않으면 알림만 안 갑니다. 대시보드와 차트는 그대로 동작합니다.
   - **비밀값은 절대 코드·README·커밋에 적지 마세요.** Secrets 에만 넣으면 됩니다.

### 공개 저장소 vs 비공개 저장소 — 꼭 알아두세요
- **GitHub Pages**: 무료(Free) 플랜에서는 **공개(Public) 저장소만** 무료로 켜집니다. 비공개(Private) 저장소에서 Pages 를 쓰려면 Pro 플랜이 필요합니다.
- **GitHub Actions(무료 분)**: 공개 저장소는 **무제한 무료**, 비공개 저장소는 월 2,000분 무료입니다. 이 스캔은 1회 1~2분, 하루 약 26회 → **월 600~1,100분**을 씁니다. 비공개면 금방 차니 **Public** 을 추천합니다.
- **공개 저장소에 올라가는 내용**: 시세로 계산한 포착 종목 목록·차트 이미지, 종목 이름·업종·뉴스 제목, 제외 종목 사유(`state/avoid.json`).
  **비밀값·토큰·개인정보·피클 대화 내용은 들어 있지 않습니다.**

---

## 🤖 자동매매(모의) 탭 — 가상 매매, 실제 주문 없음

대시보드 오른쪽 끝 **🤖 자동매매 (모의)** 탭에서 검색식 신호를 이용한 **가상(모의) 자동매매**를 켜고 끌 수 있습니다.
**증권사 계좌와 전혀 연결되지 않으며 실제 주문을 넣지 않습니다.**

- **요약 카드 6개**: 총 평가금액 · 총 수익금액(+수익률) · 현금 · 보유 평가금액 · 실현손익 합계(매도 N건) · 보유 평가손익 합계(보유 N종목)
- **설정**: 매수 검색식(13대 전체 또는 개별 검색식) · 종목당 매수금액(기본 100만원) · 최대 보유 종목(기본 10) · 익절 %(기본 5%) · 손절 %(기본 3%) · 초기 자금(기본 1,000만원)
- **버튼**: 자동매매 켜기/끄기 · 설정만 저장 · 지금 1회 실행 · 기록 초기화
- **보유 종목**: 매수가·수량·매수금액·매수시각, 현재가, 평가손익(원/%)과 **매도**(수동 가상 매도) 버튼
- **매도 체결 기록**: 최근 매도 내역과 사유(`익절` / `손절` / `수동`), 실현손익
- **가상 매매 규칙**
  - 같은 종목은 하루에 한 번만 가상 매수 (이미 보유 중이면 중복 매수 안 함)
  - 현금이 부족하거나 최대 보유 종목에 닿으면 매수 생략, 수수료·세금·슬리피지는 미반영
  - 평가손익률이 익절 % 이상이면 `익절`, -손절 % 이하이면 `손절`로 가상 매도
  - 평일 08:00~20:00 KST 자동 실행 (자동매매 켜짐 상태일 때)
- **저장 위치**
  - 💻 집 노트북(로컬 서버): `docs/paper_trade.json` 파일에 저장 → **재시작해도 기록 유지**
    - API: `GET /api/paper/state`, `POST /api/paper/config`, `POST /api/paper/run`, `POST /api/paper/sell`, `POST /api/paper/reset`
    - 5분 스캔 직후 `scripts/scan.py` 가 자동 실행합니다.
  - 🌐 GitHub Pages(정적 웹): 브라우저 `localStorage`에 저장 → 서버 없이도 **지금 1회 실행 · 수동 매도 · 초기화**가 바로 동작합니다.
    - 페이지를 열어 둔 동안 `data.json` 이 갱신될 때마다(3분) 같은 규칙으로 자동 평가합니다.
    - `docs/paper_trade.json` 을 읽고 쓰는 `scripts/scan.py` 는 GitHub Actions 에서도 같은 파일을 갱신할 수 있습니다.
- CLI로도 쓸 수 있습니다: `python3 scripts/paper_trade.py status` / `run --force` / `reset`

---

## 📁 폴더 구성

```
work-github-dashboard/
├── start_local.bat              ← 💻 Windows 로컬 실행 (더블클릭)
├── requirements.txt             ← 필요한 패키지 (requests · matplotlib · numpy · Pillow)
├── .github/workflows/scan.yml   ← 🌐 GitHub Actions 자동 스캔 정의
├── scripts/
│   ├── scan.py                  ← 13대 검색식 스캔 · data.json · 텔레그램 · 차트 생성 (+ 모의 자동매매 자동 실행)
│   ├── paper_trade.py           ← 모의(가상) 자동매매 계산 · docs/paper_trade.json 저장 (실제 주문 없음)
│   ├── render_chart.py          ← 종목 차트 PNG 렌더러
│   └── local_server.py          ← 로컬 웹 서버(8000) + 5분 자동 스캔 + .env 로더 + /api/paper/* API
├── state/                       ← 스캔 상태 (다음 스캔에 이어서 씀)
│   ├── bars_base.json.gz        ← 일봉 스냅숏 (2026-12-18 기준, 코스피·코스닥 보통주 2,543종목)
│   ├── bars_delta.json          ← 기준일 이후 일봉
│   ├── watch.json / history.json← 발송 기록 · 날짜별 포착 기록
│   ├── avoid.json               ← 제외·보류 종목 (14일)
│   ├── materials.json           ← 확인된 재료 한 줄 요약
│   ├── sectors.json / names_extra.json / top60.json / news.json
│   └── market.json / quotes.json / caught.json / extra_signals.json
└── docs/                        ← GitHub Pages 가 서빙하는 화면
    ├── index.html               ← 정적 대시보드 (data.json + charts/*.png 만 읽음)
    ├── data.json                ← 오늘 13대 포착 결과 (시드 들어 있음)
    ├── paper_trade.json         ← 모의 자동매매 설정·보유·매도 기록 (기본은 꺼짐)
    └── charts/*.png             ← 포착 종목 차트 (최근 것만)
```

## 🔎 13대 검색식과 동작 규칙

`scripts/scan.py` 는 기존 대시보드의 13개 조건검색식을 그대로 계산합니다.

1. cm슬랭 구름위 · 2. 밥그릇 3번자리 · 3. 리만슈트맥스 먼저나옴 · 4. PRO 이격도 · 5. 1- 슈퍼 파란신호 ·
6. 2- 슈퍼 수렴신호 · 7. 슈퍼트렌드바닥돌파 · 8. 래리윌리암스 월시초가 기준선 · 9. new월시초돌파 ·
10. 터틀신호 · 11. 일목 4선 상승·선행2 돌파 · 12. 일목 양운전환 · 13. 리만 신호1_바닥변곡

- **실행 시간**
  - GitHub: 평일 09:05~15:50 KST, 15분 간격 (`5,20,35,50 0-6 * * 1-5` UTC cron). 14:00~15:20 은 쉬고, 15:20~16:00 에 장 마감 일괄 1회.
  - 로컬: 평일 09:00~15:35 KST, 5분 간격 (장중에는 쉬지 않고 계산 — 크레딧 0이라 괜찮습니다).
  - 주말·휴장일·장외 시간에는 아무것도 하지 않습니다.
- **선별 규칙**은 기존과 같습니다: 유동성(당일 거래대금 ≥15억 또는 20일 평균 ≥20억), 시총 ≥300억, 종류별 상한(cm 3, bowl 2, riemann 3, …),
  같은 종목 14일 재포착 제외, `state/avoid.json` 제외(14일).
- **단순 키워드 1차 필터** (AI 검증 대신): 새로 포착된 종목마다 네이버 뉴스 **제목**을 몇 개 읽어
  - 유상증자·전환사채(CB/BW)·투자경고·투자위험·불성실공시·적자·횡령·배임·주식담보 같은 **위험 키워드만** 나오면 **보류**(텔레그램 발송 안 함, 14일 재포착 제외, `avoid.json` 기록)
  - 수주·계약·공급·투자·증설·인증·FDA·특허·실적 같은 **긍정 키워드**가 나오면 `재료있음(확정/기대)` 로 표시하고 텔레그램에 뉴스·DART 공시 링크를 붙입니다
  - 아무 키워드도 없으면 `특이 재료 없음` 으로 보냅니다
  - ⚠️ 제목 키워드만 보는 **보조 필터**입니다. AI 가 공시 원문을 읽는 정밀 검증이 아니니, 링크를 눌러 꼭 직접 확인하세요.
- **차트**: 새로 포착된 종목 위주로 PNG 를 만들고(1회 최대 10장), 3일이 지난 차트 파일은 자동 삭제해 저장소 용량을 지킵니다.
- **기준 일봉 갱신**: `bars_delta.json` 에 20거래일 이상 쌓이면 `bars_base.json.gz` 로 자동 합쳐 기준일을 옮깁니다.
- **텔레그램**: `TELEGRAM_BOT_TOKEN` 과 `TELEGRAM_CHAT_ID` 가 둘 다 있을 때만 발송합니다. 메시지는 종류별 제목 + 종목 줄(현재가·등락률·업종) + 재료/키워드 줄 + 뉴스·DART 링크입니다. 차트 이미지는 텔레그램에 붙이지 않습니다.

## ❓ 자주 겪는 문제

| 증상 | 해결 |
|---|---|
| `start_local.bat` 창이 "파이썬이 설치되어 있지 않아요" | 파이썬 설치 때 **Add python.exe to PATH** 체크 후 다시 실행 |
| `pip install` 오류 | 인터넷 연결 확인 후 다시 실행. 그래도 안 되면 명령 창에서 `py -3 -m pip install -r requirements.txt` 직접 실행 |
| 브라우저가 안 열려요 | 주소창에 `http://localhost:8000` 직접 입력 |
| 화면이 예전 그대로 | 오른쪽 위 **새로고침** 버튼. GitHub Pages 는 반영까지 1~5분 걸릴 수 있음 |
| GitHub Actions 가 빨간 X | Actions → 해당 실행 → 로그 확인. 일시적 네이버 응답 지연이면 **Re-run jobs** 한 번이면 보통 해결됩니다 |
| Actions 가 안 돌아요 | `.github/workflows/scan.yml` 이 올라갔는지, 저장소가 Public 인지 확인 |
| 자동 커밋이 안 돼요 | Settings → Actions → General → Workflow permissions 를 **Read and write permissions** 로 |
| 주말에 안 바뀌어요 | 정상입니다 (평일 장중에만 스캔) |
| 로컬과 GitHub 를 동시에 쓰면? | 각자 자기 폴더의 `state/` 를 쓰므로 섞이지 않지만, 한쪽(GitHub)만 쓰는 걸 추천합니다 |

---

*자료는 네이버 금융 시세 기준 참고용입니다. 투자 판단과 책임은 본인에게 있습니다.*
