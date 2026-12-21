"""소설 분석: 문장을 나레이션/대사로 나누고, 화자와 감정을 붙인다.

- AI 분석: Claude, Gemini, GPT 중 하나로 화자와 감정을 문맥에 맞게 판단 (각 회사 API 키 필요)
- 간단 분석: 따옴표와 단어 규칙으로 판단 (키 없이 동작)
"""
import json
import re

from tts import EMOTION_NAMES

NARRATOR = "나레이션"
CHUNK_CHARS = 6000

SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["characters", "segments"],
    "properties": {
        "characters": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["name", "gender", "age"],
                "properties": {
                    "name": {"type": "string"},
                    "gender": {"type": "string", "enum": ["남", "여", "모름"]},
                    "age": {"type": "string", "enum": ["아이", "청년", "중년", "노인", "모름"]},
                },
            },
        },
        "segments": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["speaker", "emotion", "text"],
                "properties": {
                    "speaker": {"type": "string"},
                    "emotion": {"type": "string", "enum": EMOTION_NAMES},
                    "text": {"type": "string"},
                },
            },
        },
    },
}

SYSTEM = f"""당신은 한국어 오디오북 연출가입니다. 소설 원문을 낭독용 구간으로 나눕니다.

규칙:
- 원문을 처음부터 끝까지 빠짐없이, 순서대로, 글자 그대로 옮깁니다. 요약하거나 고치지 않습니다.
- 따옴표 안의 대사는 그 대사를 말한 인물을 speaker로 합니다. 따옴표는 text에서 뺍니다.
- 대사가 아닌 서술은 speaker를 "{NARRATOR}"로 합니다. 1인칭 소설의 서술도 "{NARRATOR}"입니다.
- 한 구간은 한두 문장 정도로 짧게 나눕니다. 문단이 바뀌는 곳에서는 반드시 나눕니다.
- emotion은 그 구간을 어떤 감정으로 읽어야 하는지 문맥으로 판단해 목록에서 고릅니다: {", ".join(EMOTION_NAMES)}.
  서술은 대부분 "보통"이나 "진지"지만, 긴박하거나 슬픈 장면에서는 그에 맞게 고릅니다.
- 같은 인물은 언제나 같은 이름으로 씁니다. 이미 알려진 인물 목록이 주어지면 그 이름을 그대로 씁니다.
- 이름을 알 수 없는 인물은 "노인", "소녀", "남자1"처럼 알아볼 수 있는 이름을 붙입니다.
- characters에는 이 부분에 대사가 있는 인물만 넣고, 성별과 나이대를 짐작해 적습니다."""


def chunks(text, size=CHUNK_CHARS):
    paras = text.replace("\r", "").split("\n")
    buf, out = [], []
    n = 0
    for p in paras:
        if n + len(p) > size and buf:
            out.append("\n".join(buf))
            buf, n = [], 0
        buf.append(p)
        n += len(p) + 1
    if buf and "".join(buf).strip():
        out.append("\n".join(buf))
    return out


PROVIDERS = {
    # 이름: (기본 모델, 키 설정 이름, 환경 변수). Gemini는 무료 등급으로 쓸 수 있다.
    "Gemini": ("gemini-3.8-flash", "gemini_key", ("GEMINI_API_KEY", "GOOGLE_API_KEY")),
    "Claude": ("claude-opus-5-5", "api_key", ("ANTHROPIC_API_KEY",)),
    "GPT": ("gpt-6.3-astra", "openai_key", ("OPENAI_API_KEY",)),
}
DEFAULT_PROVIDER = "Gemini"
# 기본 모델이 계속 바쁠 때 넘어갈 모델 (Gemini는 모두 무료 모델)
BACKUP = {
    "Gemini": ["gemini-3.6-flash", "gemini-3.5-flash-lite", "gemini-3.1-flash-lite"],
    "Claude": ["claude-sonnet-5-5"],
    "GPT": [],
}
RETRY_WAITS = (3, 8, 15)


def is_busy(err):
    """서버가 바쁘거나 일시적인 오류인지 (다시 시도할 만한지)."""
    code = getattr(err, "status_code", None) or getattr(err, "code", None) or getattr(err, "status", None)
    if isinstance(code, int) and code in (429, 500, 502, 503, 504, 529):
        return True
    s = str(err).lower()
    return any(w in s for w in ("high demand", "overloaded", "unavailable", "rate limit",
                                "resource_exhausted", "503", "529", "429"))


def _call_claude(user, api_key, model):
    import anthropic

    client = anthropic.Anthropic(api_key=api_key) if api_key else anthropic.Anthropic()
    with client.beta.messages.stream(
        model=model,
        max_tokens=64000,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        thinking={"type": "adaptive"},
        output_config={"effort": "medium",
                       "format": {"type": "json_schema", "schema": SCHEMA}},
        system=SYSTEM,
        messages=[{"role": "user", "content": user}],
    ) as stream:
        msg = stream.get_final_message()
    if msg.stop_reason == "refusal":
        raise RuntimeError("Claude가 이 부분의 분석을 거절했습니다.")
    if msg.stop_reason == "max_tokens":
        raise RuntimeError("분석 결과가 너무 깁니다.")
    return "".join(b.text for b in msg.content if b.type == "text")


def _call_gemini(user, api_key, model):
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=api_key) if api_key else genai.Client()
    resp = client.models.generate_content(
        model=model,
        contents=user,
        config=types.GenerateContentConfig(
            system_instruction=SYSTEM,
            response_mime_type="application/json",
            response_json_schema=SCHEMA,
            max_output_tokens=65536,
        ),
    )
    if not resp.text:
        raise RuntimeError("Gemini가 결과를 돌려주지 않았습니다 (차단되었거나 너무 깁니다).")
    return resp.text


def _call_gpt(user, api_key, model):
    from openai import OpenAI

    client = OpenAI(api_key=api_key) if api_key else OpenAI()
    resp = client.responses.create(
        model=model,
        instructions=SYSTEM,
        input=user,
        max_output_tokens=64000,
        text={"format": {"type": "json_schema", "name": "novel_segments",
                         "schema": SCHEMA, "strict": True}},
    )
    if resp.status == "incomplete":
        raise RuntimeError("분석 결과가 너무 길거나 중간에 끊겼습니다.")
    if not resp.output_text:
        raise RuntimeError("GPT가 이 부분의 분석을 거절했습니다.")
    return resp.output_text


CALLERS = {"Claude": _call_claude, "Gemini": _call_gemini, "GPT": _call_gpt}


def analyze_with_ai(provider, text, api_key=None, model=None, progress=None, notify=None):
    """Claude, Gemini, GPT 중 하나로 분석한다. 반환: {"characters": {...}, "segments": [...]}
    서버가 바쁘면 잠시 기다렸다 다시 시도하고, 그래도 안 되면 다음 모델로 넘어간다."""
    import time

    base = CALLERS[provider]
    models = [model or PROVIDERS[provider][0]]
    models += [m for m in BACKUP.get(provider, []) if m not in models]
    state = {"i": 0}

    def call(user, key, _model):
        while True:
            m = models[state["i"]]
            for attempt in range(len(RETRY_WAITS) + 1):
                try:
                    return base(user, key, m)
                except Exception as e:
                    if not is_busy(e):
                        raise
                    if attempt < len(RETRY_WAITS):
                        if notify:
                            notify(f"{provider} 서버가 바빠서 {RETRY_WAITS[attempt]}초 뒤 다시 시도해요… ({attempt + 1}/3)")
                        time.sleep(RETRY_WAITS[attempt])
                        continue
                    if state["i"] < len(models) - 1:
                        state["i"] += 1
                        if notify:
                            notify(f"{m} 모델이 계속 바빠서 {models[state['i']]} 모델로 바꿔요…")
                        break
                    raise RuntimeError(f"서버가 계속 바빠요. 키 연결은 정상이에요. 몇 분 뒤에 다시 시도해 주세요. ({e})")
    characters = {}
    segments = []
    parts = chunks(text)
    for i, part in enumerate(parts):
        if progress:
            progress(i, len(parts))
        known = json.dumps(
            [{"name": k, **v} for k, v in characters.items()], ensure_ascii=False)
        user = f"이미 알려진 인물: {known}\n\n다음 원문을 구간으로 나누세요.\n<원문>\n{part}\n</원문>"
        try:
            data = json.loads(call(user, api_key, model))
        except Exception as e:
            raise RuntimeError(f"{i + 1}/{len(parts)}번째 부분: {e}") from e
        for c in data["characters"]:
            characters.setdefault(c["name"], {"gender": c["gender"], "age": c["age"]})
        for s in data["segments"]:
            t = s["text"].strip()
            if t:
                emo = s["emotion"] if s["emotion"] in EMOTION_NAMES else "보통"
                segments.append({"speaker": s["speaker"].strip() or NARRATOR,
                                 "emotion": emo, "text": t})
    if progress:
        progress(len(parts), len(parts))
    return {"characters": characters, "segments": segments}


def analyze_with_claude(text, api_key=None, progress=None):
    return analyze_with_ai("Claude", text, api_key, None, progress)


# ---------- 간단 분석 (키 없이) ----------
QUOTE = re.compile(r'[“"]([^”"]+)[”"]|[‘\']([^’\']{2,})[’\']|「([^」]+)」|『([^』]+)』')
SENT = re.compile(r'[^.!?…。]+[.!?…。]*\s*|[.!?…。]+\s*')
SAY = re.compile(r'([가-힣]{2,4})(?:이|가|은|는)\s*(?:[^.!?]{0,20})?'
                 r'(?:말했|물었|외쳤|소리쳤|중얼|대답|속삭|웃었|울먹|투덜|덧붙)')
EMO_WORDS = [
    ("속삭임", ("속삭", "귓속말", "나직")),
    ("분노", ("소리쳤", "고함", "화를", "화가", "노려", "버럭")),
    ("슬픔", ("울먹", "눈물", "흐느", "울었", "서글")),
    ("두려움", ("떨리는", "겁에", "두려", "무서")),
    ("기쁨", ("웃으며", "웃었", "기뻐", "환하게", "미소")),
    ("놀람", ("놀라", "깜짝", "화들짝")),
]


def guess_emotion(line, context=""):
    for emo, words in EMO_WORDS:
        if any(w in context or w in line for w in words):
            return emo
    if "!" in line:
        return "흥분"
    if "…" in line or "..." in line:
        return "슬픔"
    return "보통"


def split_sentences(text):
    return [s.strip() for s in SENT.findall(text) if s.strip()]


def analyze_simple(text):
    segments = []
    characters = {}
    unknown = ["인물A", "인물B"]
    turn = 0
    for para in text.replace("\r", "").split("\n"):
        if not para.strip():
            continue
        pos = 0
        for m in QUOTE.finditer(para):
            before = para[pos:m.start()]
            for s in split_sentences(before):
                segments.append({"speaker": NARRATOR, "emotion": "보통", "text": s})
            line = next(g for g in m.groups() if g)
            after = para[m.end():m.end() + 40]
            ctx = before[-40:] + after
            who = SAY.search(after) or SAY.search(before[-40:])
            name = who.group(1) if who else unknown[turn % 2]
            turn += 1
            characters.setdefault(name, {"gender": "모름", "age": "모름"})
            segments.append({"speaker": name, "emotion": guess_emotion(line, ctx), "text": line.strip()})
            pos = m.end()
        for s in split_sentences(para[pos:]):
            segments.append({"speaker": NARRATOR, "emotion": "보통", "text": s})
    return {"characters": characters, "segments": segments}
