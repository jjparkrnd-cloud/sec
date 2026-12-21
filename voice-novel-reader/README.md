# 음성소설 낭독기

소설을 나레이션과 인물 대사로 나누고, 인물마다 다른 목소리와 감정으로 읽어 주는 프로그램입니다.
설치 없이 HTML 파일 하나를 크롬이나 엣지로 열어서 씁니다.

## 내려받기

[Releases](https://github.com/jjparkrnd-cloud/sec/releases) 페이지에서 가장 최신 버전의 `음성소설_낭독기_vX.Y.Z.zip`을 받아 압축을 풀고,
안에 있는 `사용법.txt`를 따라 하세요.

## 폴더 구성

| 폴더/파일 | 내용 |
|---|---|
| `reader/index.html` | 낭독기 개발 원본 (계속 고치는 파일) |
| `배포자료/` | 배포 zip에 함께 넣는 안내 파일 (사용법, 라이선스, 예시 소설) |
| `build_dist.py` | 배포판을 만드는 스크립트 |
| `변경내역.txt` | 버전마다 바뀐 점 기록 |
| `voice_novel/` | 이전에 만든 윈도우용 파이썬 판 |
| `배포/` | 빌드 결과물이 생기는 곳 (저장소에는 올리지 않음) |

음성 모델(약 400MB)은 저장소에 넣지 않습니다. 프로그램이 처음 실행될 때
[Hugging Face](https://huggingface.co/supertone-oss-archive/supertonic-3)에서 브라우저로 직접 받습니다.

## 새 버전 내는 순서

1. `reader/index.html`을 고칩니다.
2. 같은 파일의 `const APP_VERSION='1.0.0'` 숫자를 올립니다.
   - 버그 수정: 1.0.0 → 1.0.1
   - 기능 추가: 1.0.0 → 1.1.0
   - 크게 바뀜: 1.0.0 → 2.0.0
3. `변경내역.txt` 맨 위에 새 버전과 바뀐 점을 적습니다.
4. `python build_dist.py`를 실행하면 `배포/음성소설_낭독기_v버전.zip`이 만들어집니다.
5. GitHub에서 Releases → Draft a new release를 누르고, 태그에 `v버전`을 적고,
   변경내역을 붙여 넣은 뒤 zip을 첨부해 Publish합니다.

사용자의 설정과 읽던 위치는 브라우저 저장소에 남아 있으므로, 새 버전 HTML로 바꿔도 그대로 이어집니다.

## 라이선스

- Supertonic 3 음성 모델: BigScience Open RAIL-M (`배포자료/라이선스_Supertonic3_모델_OpenRAIL-M.txt`)
- 자세한 내용은 `배포자료/라이선스_안내.txt`를 보세요.
