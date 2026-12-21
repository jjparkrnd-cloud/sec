@echo off
setlocal
cd /d "%~dp0"
title 음성소설 낭독기 - 실행 파일 만들기

if not exist ".venv\Scripts\python.exe" (
  echo 먼저 실행.bat을 한 번 실행해서 설치를 끝내 주세요.
  pause
  exit /b 1
)

echo 실행 파일 만드는 도구를 설치하는 중...
".venv\Scripts\python.exe" -m pip install pyinstaller==6.22.3
if errorlevel 1 goto fail

echo.
echo 실행 파일을 만드는 중... 몇 분 걸립니다.
".venv\Scripts\python.exe" -m PyInstaller --noconfirm --clean --onefile --windowed ^
  --name VoiceNovel ^
  --collect-data certifi ^
  --collect-submodules edge_tts ^
  --hidden-import pygame ^
  app.py
if errorlevel 1 goto fail

copy /y "예시_소설.txt" "dist\" >nul
echo.
echo ============================================
echo  완성: dist\VoiceNovel.exe
echo  이 파일 하나만 있으면 파이썬 없이 실행됩니다.
echo ============================================
start "" explorer "dist"
pause
exit /b 0

:fail
echo.
echo 만들기에 실패했습니다. 위의 메시지를 복사해서 알려 주세요.
pause
exit /b 1
