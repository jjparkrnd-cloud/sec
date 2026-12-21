# 배포판 만들기
#   python build_dist.py
# reader/index.html 에서 Supertonic 3 음성만 남긴 배포용 HTML을 만들고,
# 배포자료/ 의 안내 파일과 변경내역.txt 를 함께 묶어
#   배포/음성소설_낭독기_v<버전>/  폴더와  배포/음성소설_낭독기_v<버전>.zip  을 만든다.
# 버전은 reader/index.html 의 APP_VERSION 값을 그대로 쓴다.
import os, re, shutil, sys, zipfile

ROOT = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(ROOT, 'reader', 'index.html')
EXTRA = os.path.join(ROOT, '배포자료')
OUT = os.path.join(ROOT, '배포')
NAME = '음성소설_낭독기'

s = open(SRC, encoding='utf-8').read()
m = re.search(r"const APP_VERSION='([0-9]+\.[0-9]+\.[0-9]+)'", s)
if not m:
    sys.exit('reader/index.html 에서 APP_VERSION 을 찾지 못했어요')
ver = m.group(1)

def rep(a, b):
    global s
    assert a in s, a[:60]
    s = s.replace(a, b, 1)

rep("const DIST=false;", "const DIST=true;")
rep("개발 중 테스트용 웹 버전이에요. ", "")
rep("PC에 이미 받아 둔 모델 폴더(예: C:\\john_qw\\novel_v1\\음성비교\\supertonic3_model)를 고르거나 인터넷에서 받으면",
    "인터넷에서 받거나(엔진을 고르면 자동으로 받아요), 함께 받은 supertonic3_model 폴더가 있으면 그 폴더를 고르면")
rep('<option value="local">내 PC AI 음성 (Qwen3-TTS · 무료 · 사람 같은 목소리)</option>\n', '')

changelog = os.path.join(ROOT, '변경내역.txt')
if f'v{ver}' not in open(changelog, encoding='utf-8-sig').read():
    sys.exit(f'변경내역.txt 에 v{ver} 항목을 먼저 적어 주세요')

folder = f'{NAME}_v{ver}'
dst = os.path.join(OUT, folder)
if os.path.exists(dst):
    shutil.rmtree(dst)
os.makedirs(dst)
open(os.path.join(dst, f'{NAME}.html'), 'w', encoding='utf-8').write(s)
for f in sorted(os.listdir(EXTRA)):
    shutil.copy2(os.path.join(EXTRA, f), dst)
shutil.copy2(changelog, dst)

zpath = os.path.join(OUT, folder + '.zip')
with zipfile.ZipFile(zpath, 'w', zipfile.ZIP_DEFLATED) as z:
    for f in sorted(os.listdir(dst)):
        z.write(os.path.join(dst, f), f'{folder}/{f}')
print('ok', 'v' + ver, zpath)
