@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
title 13대 검색식 대시보드 (로컬)

echo ============================================================
echo   13대 검색식 대시보드 - 집 노트북에서 바로 열기
echo ============================================================
echo.

rem --- 1) 파이썬 찾기 (py 런처 우선, 없으면 python)
set "PY="
where py >nul 2>nul
if not errorlevel 1 set "PY=py -3"
if not defined PY (
  where python >nul 2>nul
  if not errorlevel 1 set "PY=python"
)
if defined PY (
  %PY% --version >nul 2>nul
  if errorlevel 1 set "PY="
)

if not defined PY (
  echo [안내] 파이썬이 설치되어 있지 않아요.
  echo        https://www.python.org/downloads/ 에서 다운로드해서 설치할 때
  echo        "Add python.exe to PATH" 를 꼭 체크해 주세요.
  echo.
  pause
  exit /b 1
)

echo [1/3] 파이썬 확인...
%PY% --version

echo [2/3] 필요한 패키지 확인/설치 (처음 한 번만 시간이 조금 걸려요)...
%PY% -m pip install --quiet --disable-pip-version-check --upgrade pip >nul 2>nul
%PY% -m pip install --quiet --disable-pip-version-check -r requirements.txt
if errorlevel 1 (
  echo [오류] 패키지 설치에 실패했어요. 인터넷 연결을 확인한 뒤 다시 실행해 주세요.
  echo.
  pause
  exit /b 1
)

echo [3/3] 서버를 켭니다. 잠시 후 브라우저가 자동으로 열려요.
echo       (이 창을 닫으면 서버가 꺼집니다)
echo.
%PY% scripts\local_server.py %*
if errorlevel 1 (
  echo.
  echo [오류] 서버가 비정상 종료되었어요. 위 메시지를 확인해 주세요.
  pause
)
endlocal
