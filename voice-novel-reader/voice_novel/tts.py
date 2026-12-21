"""음성 합성: Microsoft Edge 신경망 음성(edge-tts)으로 문장을 MP3로 만든다.

감정은 인물의 기본 속도·높낮이에 감정별 조정값을 더해서 표현한다.
"""
import asyncio
import hashlib
import os
import re

import edge_tts

# 감정 이름: (속도 %, 높낮이 Hz, 음량 %)
EMOTIONS = {
    "보통": (0, 0, 0),
    "기쁨": (8, 12, 5),
    "슬픔": (-15, -10, -15),
    "분노": (10, 4, 20),
    "두려움": (12, 15, -10),
    "놀람": (10, 25, 10),
    "속삭임": (-10, -5, -40),
    "흥분": (18, 18, 15),
    "다정": (-8, 5, -5),
    "진지": (-8, -8, 0),
}
EMOTION_NAMES = list(EMOTIONS)

# 인터넷에서 목록을 못 받을 때 쓰는 기본 목록 (한국어를 읽을 수 있는 음성)
FALLBACK_VOICES = [
    ("ko-KR-SunHiNeural", "Female"),
    ("ko-KR-InJoonNeural", "Male"),
    ("ko-KR-HyunsuMultilingualNeural", "Male"),
    ("en-US-AvaMultilingualNeural", "Female"),
    ("en-US-EmmaMultilingualNeural", "Female"),
    ("en-US-AndrewMultilingualNeural", "Male"),
    ("en-US-BrianMultilingualNeural", "Male"),
    ("fr-FR-VivienneMultilingualNeural", "Female"),
    ("de-DE-SeraphinaMultilingualNeural", "Female"),
    ("de-DE-FlorianMultilingualNeural", "Male"),
    ("fr-FR-RemyMultilingualNeural", "Male"),
    ("it-IT-GiuseppeMultilingualNeural", "Male"),
]


def list_voices():
    """한국어를 읽을 수 있는 음성 목록 [(이름, 성별)]. 한국어 음성이 앞에 온다."""
    try:
        voices = asyncio.run(edge_tts.list_voices())
        out = [(v["ShortName"], v.get("Gender", ""))
               for v in voices
               if v["Locale"].lower().startswith("ko") or "Multilingual" in v["ShortName"]]
        if out:
            out.sort(key=lambda x: (not x[0].startswith("ko-"), x[0]))
            return out
    except Exception:
        pass
    return list(FALLBACK_VOICES)


def prosody(base_rate, base_pitch, emotion, intensity=1.0, calm=False):
    """intensity: 감정 표현 세기(0~1). calm: 차분하게 - 조금 느리고 높낮이 변화를 줄인다.
    신경망 음성은 높낮이를 크게 바꿀수록 기계음처럼 들리므로 차분 모드에서는 작게 쓴다."""
    r, p, v = EMOTIONS.get(emotion, (0, 0, 0))
    r, p, v = r * intensity, p * intensity, v * intensity
    base_pitch = int(base_pitch)
    if calm:
        base_pitch = max(-6, min(6, round(base_pitch * 0.4)))
        p *= 0.5
        r -= 6
    rate = max(-50, min(100, round(int(base_rate) + r)))
    pitch = max(-50, min(50, round(base_pitch + p)))
    vol = max(-90, min(50, round(v)))
    return f"{rate:+d}%", f"{pitch:+d}Hz", f"{vol:+d}%"


def speakable(text):
    """읽을 때만 문장부호를 다듬는다. '……', '!!!', '......!' 같은 것을 소리 내어 읽지 않게 한다."""
    s = str(text)
    s = re.sub(r'[“”"‘’「」『』《》〈〉\[\]()（）*~＊～_#=]+', ' ', s)
    s = re.sub(r'(?:\.{2,}|…+|·{2,}|ㆍ{2,})', ', ', s)
    s = re.sub(r'[!?！？]+', lambda m: '?' if ('?' in m.group() or '？' in m.group()) else '!', s)
    s = re.sub(r'[-—–]{2,}', ', ', s)
    s = re.sub(r'\s*([,!?.])(?:\s*[,.])+', r'\1', s)
    s = re.sub(r',\s*([!?])', r'\1', s)
    s = re.sub(r'^[\s,.!?]+', '', s)
    s = re.sub(r'\s{2,}', ' ', s).strip()
    return s if re.search(r'[0-9A-Za-z가-힣ㄱ-ㅎㅏ-ㅣ一-龥ぁ-んァ-ン]', s) else ''


def cache_path(cache_dir, text, voice, rate, pitch, volume):
    key = hashlib.sha1(f"{voice}|{rate}|{pitch}|{volume}|{text}".encode("utf-8")).hexdigest()
    return os.path.join(cache_dir, key + ".mp3")


def synth(text, voice, rate, pitch, volume, cache_dir):
    """문장 하나를 MP3로 만들고 파일 경로를 돌려준다 (읽을 게 없으면 None). 같은 설정이면 저장된 파일을 다시 쓴다."""
    os.makedirs(cache_dir, exist_ok=True)
    text = speakable(text)
    if not text:
        return None  # 문장부호뿐인 구간: 읽지 않는다
    path = cache_path(cache_dir, text, voice, rate, pitch, volume)
    if os.path.exists(path) and os.path.getsize(path) > 0:
        return path
    tmp = path + ".part"

    async def run():
        com = edge_tts.Communicate(text, voice, rate=rate, pitch=pitch, volume=volume)
        await com.save(tmp)

    asyncio.run(run())
    os.replace(tmp, path)
    return path
