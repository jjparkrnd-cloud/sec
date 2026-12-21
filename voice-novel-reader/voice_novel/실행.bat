@echo off
setlocal
cd /d "%~dp0"
title 음성소설 낭독기

rem 이미 설치가 끝났으면 바로 실행
rem requirements.txt가 바뀌었으면(새 기능) 다시 설치
if exist ".venv\Scripts\pythonw.exe" if exist ".venv\installed.txt" fc /b requirements.txt ".venv\installed.txt" >nul 2>nul && goto run

echo ============================================
echo  음성소설 낭독기 - 처음 실행 준비
echo ============================================
echo.

set "PY="
call :findpy
if defined PY goto havepy

echo 파이썬이 설치되어 있지 않습니다. 자동으로 설치합니다 (Python 3.12).
echo 설치 확인 창이 뜨면 "예"를 눌러 주세요. 몇 분 걸릴 수 있습니다.
echo.
where winget >nul 2>nul
if errorlevel 1 goto manual
winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements
call :findpy
if defined PY goto havepy

:manual
echo.
echo 자동 설치를 하지 못했습니다. 열리는 웹페이지에서 파이썬을 받아 설치해 주세요.
echo 설치 첫 화면에서 "Add python.exe to PATH"에 꼭 체크하세요.
echo 설치가 끝나면 이 창을 닫고 실행.bat을 다시 두 번 누르세요.
start "" "https://www.python.org/downloads/windows/"
pause
exit /b 1

:havepy
echo 사용할 파이썬: %PY%
echo.
if not exist ".venv\Scripts\python.exe" (
  echo 실행 환경을 만드는 중...
  "%PY%" -m venv .venv
  if errorlevel 1 goto fail
)
echo 필요한 프로그램을 설치하는 중... 1~2분 걸립니다.
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto fail
copy /y requirements.txt ".venv\installed.txt" >nul
echo.
echo 준비가 끝났습니다. 프로그램을 엽니다.

:run
start "" ".venv\Scripts\pythonw.exe" app.py
exit /b 0

:fail
echo.
echo 설치 중 문제가 생겼습니다. 위의 메시지를 복사해서 알려 주세요.
pause
exit /b 1

rem ---- 파이썬 찾기 (마이크로소프트 스토어 바로가기는 건너뜀) ----
:findpy
set "PY="
for %%V in (3.13 3.12 3.11 3.10 3.14) do (
  if not defined PY (
    py -%%V -c "import sys" >nul 2>nul && for /f "delims=" %%P in ('py -%%V -c "import sys;print(sys.executable)"') do set "PY=%%P"
  )
)
if defined PY exit /b 0
for %%D in (Python313 Python312 Python311 Python310 Python314) do (
  if not defined PY if exist "%LOCALAPPDATA%\Programs\Python\%%D\python.exe" set "PY=%LOCALAPPDATA%\Programs\Python\%%D\python.exe"
  if not defined PY if exist "%ProgramFiles%\Python\%%D\python.exe" set "PY=%ProgramFiles%\Python\%%D\python.exe"
  if not defined PY if exist "%ProgramFiles%\%%D\python.exe" set "PY=%ProgramFiles%\%%D\python.exe"
)
if defined PY exit /b 0
for /f "delims=" %%P in ('where python 2^>nul') do (
  if not defined PY (
    echo %%P | find /i "WindowsApps" >nul || set "PY=%%P"
  )
)
exit /b 0
