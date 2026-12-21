"""음성소설 낭독기 - 인물마다 다른 목소리, 감정을 살려 소설을 읽어 준다.

실행: python app.py
"""
import json
import os
import queue
import threading
import time
import tkinter as tk
from concurrent.futures import ThreadPoolExecutor
from tkinter import filedialog, messagebox, simpledialog, ttk

import analyzer
import tts
from analyzer import NARRATOR

APP_DIR = os.path.join(os.path.expanduser("~"), ".voice_novel")
CACHE_DIR = os.path.join(APP_DIR, "cache")
CONFIG = os.path.join(APP_DIR, "config.json")
LAST = os.path.join(APP_DIR, "last_session.json")

MALE = ["ko-KR-HyunsuMultilingualNeural", "en-US-AndrewMultilingualNeural",
        "en-US-BrianMultilingualNeural", "de-DE-FlorianMultilingualNeural",
        "fr-FR-RemyMultilingualNeural", "it-IT-GiuseppeMultilingualNeural",
        "ko-KR-InJoonNeural"]
FEMALE = ["ko-KR-SunHiNeural", "en-US-AvaMultilingualNeural",
          "en-US-EmmaMultilingualNeural", "fr-FR-VivienneMultilingualNeural",
          "de-DE-SeraphinaMultilingualNeural"]
AGE_SHIFT = {"아이": (20, 5), "청년": (4, 3), "중년": (-3, -3), "노인": (-12, -12), "모름": (0, 0)}


def load_config():
    try:
        with open(CONFIG, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_config(cfg):
    os.makedirs(APP_DIR, exist_ok=True)
    with open(CONFIG, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)


def read_text_file(path):
    raw = open(path, "rb").read()
    for enc in ("utf-8-sig", "cp949", "utf-16"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def assign_voices(characters, available, existing=None):
    """인물마다 겹치지 않게 목소리를 정해 준다. 이미 정한 인물은 그대로 둔다."""
    avail = {v for v, _ in available}
    males = [v for v in MALE if v in avail] or [v for v, g in available if g == "Male"]
    females = [v for v in FEMALE if v in avail] or [v for v, g in available if g == "Female"]
    if not males:
        males = [available[0][0]]
    if not females:
        females = [available[0][0]]
    out = dict(existing or {})
    out.setdefault(NARRATOR, {"voice": "ko-KR-InJoonNeural" if "ko-KR-InJoonNeural" in avail
                              else males[-1], "pitch": 0, "rate": 0})
    used = {}
    for v in out.values():
        used[v["voice"]] = used.get(v["voice"], 0) + 1
    for name, info in characters.items():
        if name in out:
            continue
        g = info.get("gender", "모름")
        pool = females if g == "여" else males if g == "남" else (males + females)
        voice = min(pool, key=lambda v: (used.get(v, 0), pool.index(v)))
        n = used.get(voice, 0)
        used[voice] = n + 1
        dp, dr = AGE_SHIFT.get(info.get("age", "모름"), (0, 0))
        # 같은 목소리를 다시 쓰면 높낮이를 바꿔 구별되게 한다
        shift = [0, 8, -8, 14, -14][n % 5]
        out[name] = {"voice": voice, "pitch": dp + shift, "rate": dr}
    return out


class App:
    def __init__(self, root):
        self.root = root
        root.title("음성소설 낭독기")
        root.geometry("1180x720")
        self.cfg = load_config()
        self.voices = tts.FALLBACK_VOICES
        self.project = {"text": "", "characters": {}, "segments": [], "voices": {}}
        self.project_path = None
        self.ui_q = queue.Queue()
        self.pool = ThreadPoolExecutor(max_workers=3)
        self.futures = {}
        self.playing = False
        self.paused = False
        self.stop_flag = threading.Event()
        self.mixer_ok = False
        self.build()
        self.root.after(50, self.pump)
        threading.Thread(target=self.load_voices, daemon=True).start()
        self.init_mixer()
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.restore_last()

    # ---------- 이어 듣기: 마지막 상태 자동 저장 ----------
    def autosave(self):
        """지금 글, 분석 결과, 목소리 설정, 읽던 위치를 자동으로 저장한다."""
        if not self.project.get("text"):
            return
        try:
            os.makedirs(APP_DIR, exist_ok=True)
            tmp = LAST + ".part"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"project": self.project, "project_path": self.project_path}, f,
                          ensure_ascii=False)
            os.replace(tmp, LAST)
        except Exception:
            pass

    def restore_last(self):
        try:
            with open(LAST, encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            return
        self.project = data.get("project") or self.project
        self.project.setdefault("position", 0)
        self.project_path = data.get("project_path")
        self.refresh()
        segs = self.project.get("segments") or []
        if segs:
            pos = min(int(self.project.get("position", 0)), len(segs) - 1)
            self.select(pos)
            if pos > 0:
                self.play_btn.config(text=f"▶ 이어 듣기 ({pos + 1}번째 문장부터)")
            self.set_status(f"지난번 글을 불러왔어요. {pos + 1}/{len(segs)}번째 문장부터 이어 들을 수 있어요.",
                            pos, len(segs))
        else:
            self.set_status("지난번에 불러온 글이 있어요. 분석을 누르세요.")

    def select(self, i):
        iid = str(i)
        if self.seg_tree.exists(iid):
            self.seg_tree.selection_set(iid)
            self.seg_tree.see(iid)

    def on_close(self):
        self.stop()
        self.autosave()
        if self.project_path and self.project.get("segments"):
            try:
                with open(self.project_path, "w", encoding="utf-8") as f:
                    json.dump(self.project, f, ensure_ascii=False, indent=1)
            except Exception:
                pass
        self.pool.shutdown(wait=False, cancel_futures=True)
        self.root.destroy()

    # ---------- 화면 ----------
    def build(self):
        style = ttk.Style()
        try:
            style.theme_use("vista")
        except tk.TclError:
            pass
        font = ("맑은 고딕", 10)
        style.configure("Treeview", rowheight=26, font=font)
        style.configure("Treeview.Heading", font=("맑은 고딕", 10, "bold"))
        style.configure("TButton", font=font, padding=6)
        style.configure("TLabel", font=font)

        bar = ttk.Frame(self.root, padding=6)
        bar.pack(fill="x")
        for text, cmd in [("텍스트 파일 열기", self.open_text), ("글 붙여넣기", self.paste_text)]:
            ttk.Button(bar, text=text, command=cmd).pack(side="left", padx=2)
        ttk.Separator(bar, orient="vertical").pack(side="left", fill="y", padx=6)
        self.provider = ttk.Combobox(bar, values=list(analyzer.PROVIDERS), width=8, state="readonly")
        self.provider.set(self.cfg.get("provider", analyzer.DEFAULT_PROVIDER))
        self.provider.bind("<<ComboboxSelected>>", lambda e: self._save_provider())
        self.provider.pack(side="left", padx=2)
        for text, cmd in [("AI 분석", self.analyze_ai), ("간단 분석", self.analyze_simple),
                          ("API 키 설정", self.set_key)]:
            ttk.Button(bar, text=text, command=cmd).pack(side="left", padx=2)
        ttk.Separator(bar, orient="vertical").pack(side="left", fill="y", padx=6)
        for text, cmd in [("프로젝트 저장", self.save_project), ("프로젝트 열기", self.open_project),
                          ("MP3로 저장", self.export_mp3)]:
            ttk.Button(bar, text=text, command=cmd).pack(side="left", padx=2)

        play = ttk.Frame(self.root, padding=(6, 0))
        play.pack(fill="x")
        self.play_btn = ttk.Button(play, text="▶ 재생", command=self.toggle_play)
        self.play_btn.pack(side="left", padx=2)
        ttk.Button(play, text="■ 정지", command=self.stop).pack(side="left", padx=2)
        ttk.Label(play, text="  목록에서 문장을 두 번 누르면 그 자리부터 읽어요.").pack(side="left")

        pane = ttk.PanedWindow(self.root, orient="horizontal")
        pane.pack(fill="both", expand=True, padx=6, pady=6)

        # 왼쪽: 구간 목록
        left = ttk.Frame(pane)
        pane.add(left, weight=3)
        cols = ("no", "speaker", "emotion", "text")
        self.seg_tree = ttk.Treeview(left, columns=cols, show="headings", selectmode="browse")
        for c, t, w in zip(cols, ("#", "화자", "감정", "내용"), (50, 110, 70, 600)):
            self.seg_tree.heading(c, text=t)
            self.seg_tree.column(c, width=w, stretch=(c == "text"), anchor="w")
        sb = ttk.Scrollbar(left, orient="vertical", command=self.seg_tree.yview)
        self.seg_tree.configure(yscrollcommand=sb.set)
        self.seg_tree.grid(row=0, column=0, sticky="nsew")
        sb.grid(row=0, column=1, sticky="ns")
        left.rowconfigure(0, weight=1)
        left.columnconfigure(0, weight=1)
        self.seg_tree.bind("<Double-1>", lambda e: self.play_from_selected())
        self.seg_tree.bind("<<TreeviewSelect>>", lambda e: self.on_seg_select())
        self.seg_tree.tag_configure("now", background="#ffe1d6")

        ed = ttk.Frame(left, padding=(0, 6))
        ed.grid(row=1, column=0, columnspan=2, sticky="ew")
        ttk.Label(ed, text="선택한 문장  화자").pack(side="left")
        self.seg_speaker = ttk.Combobox(ed, width=14)
        self.seg_speaker.pack(side="left", padx=4)
        ttk.Label(ed, text="감정").pack(side="left")
        self.seg_emotion = ttk.Combobox(ed, values=tts.EMOTION_NAMES, width=8, state="readonly")
        self.seg_emotion.pack(side="left", padx=4)
        ttk.Button(ed, text="바꾸기", command=self.apply_seg).pack(side="left", padx=2)
        ttk.Button(ed, text="이 문장 듣기", command=self.preview_seg).pack(side="left", padx=2)

        # 오른쪽: 인물과 목소리
        right = ttk.Frame(pane)
        pane.add(right, weight=2)
        ttk.Label(right, text="인물별 목소리", font=("맑은 고딕", 11, "bold")).pack(anchor="w")
        cols = ("name", "info", "voice", "pitch", "rate")
        self.ch_tree = ttk.Treeview(right, columns=cols, show="headings", selectmode="browse", height=12)
        for c, t, w in zip(cols, ("인물", "성별·나이", "목소리", "높낮이", "속도"), (90, 80, 200, 55, 55)):
            self.ch_tree.heading(c, text=t)
            self.ch_tree.column(c, width=w, anchor="w")
        self.ch_tree.pack(fill="both", expand=True)
        self.ch_tree.bind("<<TreeviewSelect>>", lambda e: self.on_ch_select())

        f = ttk.Frame(right, padding=(0, 8))
        f.pack(fill="x")
        ttk.Label(f, text="목소리").grid(row=0, column=0, sticky="w")
        self.ch_voice = ttk.Combobox(f, width=34, state="readonly")
        self.ch_voice.grid(row=0, column=1, columnspan=2, sticky="ew", pady=2)
        ttk.Label(f, text="높낮이").grid(row=1, column=0, sticky="w")
        self.ch_pitch = tk.IntVar(value=0)
        tk.Scale(f, from_=-40, to=40, orient="horizontal", variable=self.ch_pitch,
                 length=220).grid(row=1, column=1, sticky="ew")
        ttk.Label(f, text="속도").grid(row=2, column=0, sticky="w")
        self.ch_rate = tk.IntVar(value=0)
        tk.Scale(f, from_=-40, to=60, orient="horizontal", variable=self.ch_rate,
                 length=220).grid(row=2, column=1, sticky="ew")
        b = ttk.Frame(f)
        b.grid(row=3, column=0, columnspan=3, sticky="w", pady=4)
        ttk.Button(b, text="적용", command=self.apply_ch).pack(side="left", padx=2)
        ttk.Button(b, text="미리듣기", command=self.preview_ch).pack(side="left", padx=2)
        ttk.Button(b, text="목소리 자동 배정", command=self.reassign).pack(side="left", padx=2)
        f.columnconfigure(1, weight=1)

        g = ttk.LabelFrame(right, text="읽는 느낌", padding=6)
        g.pack(fill="x", pady=(0, 6))
        self.calm = tk.BooleanVar(value=self.cfg.get("calm", True))
        ttk.Checkbutton(g, text="차분하게 읽기 (덜 기계적으로)", variable=self.calm,
                        command=self.save_feel).grid(row=0, column=0, columnspan=2, sticky="w")
        ttk.Label(g, text="감정 세기").grid(row=1, column=0, sticky="w")
        self.intensity = tk.IntVar(value=self.cfg.get("intensity", 40))
        tk.Scale(g, from_=0, to=100, orient="horizontal", variable=self.intensity, length=200,
                 command=lambda e: self.save_feel()).grid(row=1, column=1, sticky="ew")
        g.columnconfigure(1, weight=1)

        ttk.Label(right, text="감정은 문장마다 속도·높낮이·음량을 바꿔서 표현해요.\n"
                              "높낮이·속도는 인물의 기본값이에요.", foreground="#666").pack(anchor="w")

        st = ttk.Frame(self.root, padding=6)
        st.pack(fill="x")
        self.status = ttk.Label(st, text="텍스트 파일을 열거나 글을 붙여넣으세요.")
        self.status.pack(side="left")
        self.prog = ttk.Progressbar(st, length=240, mode="determinate")
        self.prog.pack(side="right")

    def save_feel(self):
        self.cfg["calm"] = bool(self.calm.get())
        self.cfg["intensity"] = int(self.intensity.get())
        save_config(self.cfg)

    def feel(self):
        return self.intensity.get() / 100, bool(self.calm.get())

    # ---------- 도우미 ----------
    def post(self, fn, *args):
        self.ui_q.put((fn, args))

    def pump(self):
        try:
            while True:
                fn, args = self.ui_q.get_nowait()
                fn(*args)
        except queue.Empty:
            pass
        self.root.after(50, self.pump)

    def set_status(self, text, value=None, maximum=None):
        self.status.config(text=text)
        if maximum is not None:
            self.prog.config(maximum=max(1, maximum))
        if value is not None:
            self.prog.config(value=value)

    def init_mixer(self):
        try:
            import pygame
            pygame.mixer.init()
            self.pg = pygame
            self.mixer_ok = True
        except Exception as e:
            self.mixer_ok = False
            self.set_status(f"소리 장치를 열지 못했어요: {e}")

    def load_voices(self):
        v = tts.list_voices()
        self.post(self._set_voices, v)

    def _set_voices(self, v):
        self.voices = v
        self.ch_voice.config(values=[f"{n} ({'여' if g == 'Female' else '남' if g == 'Male' else g})"
                                     for n, g in v])

    def voice_label(self, name):
        for n, g in self.voices:
            if n == name:
                return f"{n} ({'여' if g == 'Female' else '남' if g == 'Male' else g})"
        return name

    # ---------- 글 불러오기 ----------
    def open_text(self):
        path = filedialog.askopenfilename(filetypes=[("텍스트", "*.txt"), ("모든 파일", "*.*")])
        if not path:
            return
        self.set_text(read_text_file(path), os.path.basename(path))

    def paste_text(self):
        win = tk.Toplevel(self.root)
        win.title("글 붙여넣기")
        win.geometry("700x500")
        txt = tk.Text(win, wrap="word", font=("맑은 고딕", 11))
        txt.pack(fill="both", expand=True, padx=6, pady=6)
        txt.insert("1.0", self.project.get("text", ""))

        def ok():
            self.set_text(txt.get("1.0", "end").strip(), "붙여넣은 글")
            win.destroy()
        ttk.Button(win, text="확인", command=ok).pack(pady=6)

    def set_text(self, text, label):
        self.stop()
        self.project = {"text": text, "characters": {}, "segments": [], "voices": {}, "position": 0}
        self.project_path = None
        self.refresh()
        self.autosave()
        self.set_status(f"{label}: {len(text):,}자. ‘Claude로 분석’이나 ‘간단 분석’을 누르세요.", 0)

    # ---------- 분석 ----------
    def _save_provider(self):
        self.cfg["provider"] = self.provider.get()
        save_config(self.cfg)

    def analyze_ai(self):
        if not self.project["text"].strip():
            messagebox.showinfo("음성소설", "먼저 글을 불러오세요.")
            return
        prov = self.provider.get() or analyzer.DEFAULT_PROVIDER
        default_model, key_name, envs = analyzer.PROVIDERS[prov]
        key = self.cfg.get(key_name) or None
        model = self.cfg.get(key_name + "_model") or default_model
        if not key and not any(os.environ.get(e) for e in envs):
            if prov != "Claude" or not messagebox.askyesno(
                    "API 키", "저장된 Claude API 키가 없어요. ‘ant auth login’으로 로그인해 두었다면 "
                             "그대로 진행돼요.\n계속할까요? (아니요를 누르면 키를 입력할 수 있어요)"):
                if prov != "Claude":
                    messagebox.showinfo("API 키", f"{prov} API 키를 먼저 넣어 주세요.")
                self.set_key()
                key = self.cfg.get(key_name) or None
                model = self.cfg.get(key_name + "_model") or default_model
                if not key:
                    return
        self.stop()
        self.set_status(f"{prov}가 화자와 감정을 분석하는 중… ({model})", 0, 1)

        def prog(i, n):
            self.post(self.set_status, f"{prov} 분석 중… {i}/{n} 부분", i, n)

        def run():
            try:
                res = analyzer.analyze_with_ai(prov, self.project["text"], key, model, prog,
                                              lambda m: self.post(self.set_status, m))
                self.post(self.apply_analysis, res, f"{prov} 분석")
            except Exception as ex:
                self.post(self.fail, f"{prov} 분석에 실패했어요: {ex}")
        threading.Thread(target=run, daemon=True).start()

    def analyze_simple(self):
        if not self.project["text"].strip():
            messagebox.showinfo("음성소설", "먼저 글을 불러오세요.")
            return
        self.stop()
        self.apply_analysis(analyzer.analyze_simple(self.project["text"]), "간단 분석")

    def apply_analysis(self, res, label):
        self.project["characters"] = res["characters"]
        self.project["segments"] = res["segments"]
        for s in res["segments"]:
            if s["speaker"] != NARRATOR and s["speaker"] not in self.project["characters"]:
                self.project["characters"][s["speaker"]] = {"gender": "모름", "age": "모름"}
        self.project["voices"] = assign_voices(self.project["characters"], self.voices)
        self.project["position"] = 0
        self.refresh()
        self.autosave()
        n = len(self.project["characters"])
        self.set_status(f"{label} 완료: {len(res['segments'])}구간, 인물 {n}명. 재생을 누르세요.", 0)

    def fail(self, msg):
        self.set_status(msg, 0)
        messagebox.showerror("음성소설", msg)

    def set_key(self):
        """세 회사의 API 키와 모델 이름을 넣는 창. 키는 이 컴퓨터에만 저장된다."""
        win = tk.Toplevel(self.root)
        win.title("API 키 설정")
        win.transient(self.root)
        win.grab_set()
        frm = ttk.Frame(win, padding=12)
        frm.pack(fill="both", expand=True)
        ttk.Label(frm, text="쓰려는 회사의 키만 넣으면 돼요. 키는 이 컴퓨터에만 저장돼요.").grid(
            row=0, column=0, columnspan=3, sticky="w", pady=(0, 8))
        ttk.Label(frm, text="API 키").grid(row=1, column=1, sticky="w")
        ttk.Label(frm, text="모델 (비워 두면 기본값)").grid(row=1, column=2, sticky="w")
        entries = {}
        for r, (prov, (default_model, key_name, _)) in enumerate(analyzer.PROVIDERS.items(), start=2):
            ttk.Label(frm, text=prov).grid(row=r, column=0, sticky="w", padx=(0, 8), pady=3)
            k = ttk.Entry(frm, width=40, show="*")
            k.insert(0, self.cfg.get(key_name, ""))
            k.grid(row=r, column=1, pady=3)
            m = ttk.Entry(frm, width=22)
            m.insert(0, self.cfg.get(key_name + "_model", ""))
            m.grid(row=r, column=2, padx=(8, 0), pady=3)
            ttk.Label(frm, text=f"기본: {default_model}", foreground="#666").grid(
                row=r, column=3, sticky="w", padx=6)
            entries[key_name] = (k, m)
        ttk.Label(frm, text="무료: Gemini (aistudio.google.com에서 구글 계정으로 키 발급, 카드 등록 없음)\n"
                            "유료: Claude (platform.claude.com), GPT (platform.openai.com)\n"
                            "Gemini 무료 등급은 보낸 글이 구글 서비스 개선에 쓰일 수 있어요.", foreground="#666", justify="left").grid(
            row=6, column=0, columnspan=4, sticky="w", pady=(8, 0))

        def ok():
            for key_name, (k, m) in entries.items():
                self.cfg[key_name] = k.get().strip()
                self.cfg[key_name + "_model"] = m.get().strip()
            save_config(self.cfg)
            win.destroy()
        ttk.Button(frm, text="저장", command=ok).grid(row=7, column=0, columnspan=4, pady=(10, 0))
        self.root.wait_window(win)

    # ---------- 목록 표시 ----------
    def refresh(self):
        self.seg_tree.delete(*self.seg_tree.get_children())
        for i, s in enumerate(self.project["segments"]):
            self.seg_tree.insert("", "end", iid=str(i),
                                 values=(i + 1, s["speaker"], s["emotion"], s["text"]))
        self.ch_tree.delete(*self.ch_tree.get_children())
        names = [NARRATOR] + list(self.project["characters"])
        for name in names:
            v = self.project["voices"].get(name)
            if not v:
                continue
            info = self.project["characters"].get(name, {})
            gi = "" if name == NARRATOR else f"{info.get('gender', '')}·{info.get('age', '')}"
            self.ch_tree.insert("", "end", iid=name,
                                values=(name, gi, v["voice"], v["pitch"], v["rate"]))
        self.seg_speaker.config(values=names)

    def on_seg_select(self):
        sel = self.seg_tree.selection()
        if not sel:
            return
        s = self.project["segments"][int(sel[0])]
        self.seg_speaker.set(s["speaker"])
        self.seg_emotion.set(s["emotion"])

    def apply_seg(self):
        sel = self.seg_tree.selection()
        if not sel:
            return
        i = int(sel[0])
        s = self.project["segments"][i]
        sp = self.seg_speaker.get().strip() or NARRATOR
        s["speaker"], s["emotion"] = sp, self.seg_emotion.get() or "보통"
        if sp != NARRATOR and sp not in self.project["characters"]:
            self.project["characters"][sp] = {"gender": "모름", "age": "모름"}
            self.project["voices"] = assign_voices(self.project["characters"], self.voices,
                                                   self.project["voices"])
        self.refresh()
        self.autosave()
        self.select(i)

    def on_ch_select(self):
        sel = self.ch_tree.selection()
        if not sel:
            return
        v = self.project["voices"][sel[0]]
        self.ch_voice.set(self.voice_label(v["voice"]))
        self.ch_pitch.set(v["pitch"])
        self.ch_rate.set(v["rate"])

    def apply_ch(self):
        sel = self.ch_tree.selection()
        if not sel:
            return
        name = sel[0]
        voice = self.ch_voice.get().split(" (")[0] or self.project["voices"][name]["voice"]
        self.project["voices"][name] = {"voice": voice, "pitch": self.ch_pitch.get(),
                                        "rate": self.ch_rate.get()}
        self.refresh()
        self.autosave()
        self.ch_tree.selection_set(name)

    def reassign(self):
        self.project["voices"] = assign_voices(self.project["characters"], self.voices)
        self.refresh()

    # ---------- 음성 ----------
    def params(self, i):
        s = self.project["segments"][i]
        v = self.project["voices"].get(s["speaker"]) or self.project["voices"].get(NARRATOR) \
            or {"voice": "ko-KR-InJoonNeural", "pitch": 0, "rate": 0}
        rate, pitch, vol = tts.prosody(v["rate"], v["pitch"], s["emotion"], *self.feel())
        return s["text"], v["voice"], rate, pitch, vol

    def audio_future(self, i):
        p = self.params(i)
        f = self.futures.get(p)
        if f is None or (f.done() and f.exception()):
            f = self.pool.submit(tts.synth, *p, CACHE_DIR)
            self.futures[p] = f
        return f

    def play_file(self, path, stopped=None):
        stopped = stopped or self.stop_flag.is_set
        if path is None:  # 문장부호뿐인 구간은 잠깐 쉬고 넘어간다
            time.sleep(0.4)
            return
        self.pg.mixer.music.load(path)
        self.pg.mixer.music.play()
        while (self.pg.mixer.music.get_busy() or self.paused) and not stopped():
            time.sleep(0.05)
        self.pg.mixer.music.stop()
        try:
            self.pg.mixer.music.unload()
        except Exception:
            pass

    def preview(self, text, voice, rate, pitch, vol):
        if not self.mixer_ok:
            return
        self.stop()

        def run():
            try:
                path = tts.synth(text, voice, rate, pitch, vol, CACHE_DIR)
                self.stop_flag.clear()
                self.play_file(path)
            except Exception as e:
                self.post(self.fail, f"음성을 만들지 못했어요 (인터넷 연결을 확인하세요): {e}")
        threading.Thread(target=run, daemon=True).start()

    def preview_seg(self):
        sel = self.seg_tree.selection()
        if sel:
            self.preview(*self.params(int(sel[0])))

    def preview_ch(self):
        sel = self.ch_tree.selection()
        if not sel:
            return
        voice = self.ch_voice.get().split(" (")[0]
        name = sel[0]
        line = next((s["text"] for s in self.project["segments"] if s["speaker"] == name),
                    "안녕하세요. 제 목소리는 이렇게 들려요.")
        r, p, v = tts.prosody(self.ch_rate.get(), self.ch_pitch.get(), "보통", *self.feel())
        self.preview(line, voice, r, p, v)

    # ---------- 재생 ----------
    def toggle_play(self):
        if not self.mixer_ok:
            messagebox.showerror("음성소설", "소리 장치를 열지 못했어요. pygame 설치를 확인하세요.")
            return
        if self.playing:
            self.paused = not self.paused
            if self.paused:
                self.pg.mixer.music.pause()
            else:
                self.pg.mixer.music.unpause()
            self.play_btn.config(text="▶ 이어 듣기" if self.paused else "❚❚ 일시정지")
            return
        sel = self.seg_tree.selection()
        self.start(int(sel[0]) if sel else 0)

    def play_from_selected(self):
        sel = self.seg_tree.selection()
        if sel:
            self.stop()
            self.start(int(sel[0]))

    def start(self, idx):
        segs = self.project["segments"]
        if not segs:
            messagebox.showinfo("음성소설", "먼저 글을 분석하세요.")
            return
        self.gen = getattr(self, "gen", 0) + 1
        self.stop_flag.clear()
        self.playing, self.paused = True, False
        self.play_btn.config(text="❚❚ 일시정지")
        threading.Thread(target=self.worker, args=(idx, self.gen), daemon=True).start()

    def worker(self, idx, gen):
        n = len(self.project["segments"])
        finished = False

        def stopped():  # 정지했거나, 다른 자리에서 새로 재생을 시작했으면 멈춘다
            return self.stop_flag.is_set() or self.gen != gen
        try:
            for i in range(idx, n):
                if stopped():
                    break
                f = self.audio_future(i)
                for j in (i + 1, i + 2, i + 3):
                    if j < n:
                        self.audio_future(j)
                self.post(self.mark, i, n)
                path = f.result()
                if stopped():
                    break
                self.play_file(path, stopped)
            else:
                finished = not stopped()
        except Exception as e:
            if not stopped():
                self.post(self.fail, f"재생 중 문제가 생겼어요 (인터넷 연결을 확인하세요): {e}")
        if self.gen == gen:
            self.post(self.done, finished)

    def mark(self, i, n):
        for it in self.seg_tree.tag_has("now"):
            self.seg_tree.item(it, tags=())
        self.seg_tree.item(str(i), tags=("now",))
        self.select(i)
        self.project["position"] = i
        self.autosave()
        s = self.project["segments"][i]
        self.set_status(f"{i + 1}/{n}  {s['speaker']} · {s['emotion']}", i + 1, n)

    def done(self, finished=False):
        self.playing, self.paused = False, False
        if finished:
            self.project["position"] = 0
            self.autosave()
            self.set_status("끝까지 다 읽었어요.")
            self.play_btn.config(text="▶ 재생")
        else:
            pos = self.project.get("position", 0)
            self.play_btn.config(text="▶ 이어 듣기" if pos > 0 else "▶ 재생")

    def stop(self):
        self.stop_flag.set()
        self.paused = False
        if self.mixer_ok:
            try:
                self.pg.mixer.music.stop()
            except Exception:
                pass

    # ---------- 저장 ----------
    def save_project(self):
        if not self.project["segments"]:
            messagebox.showinfo("음성소설", "저장할 분석 결과가 없어요.")
            return
        path = self.project_path or filedialog.asksaveasfilename(
            defaultextension=".vnovel.json", filetypes=[("음성소설 프로젝트", "*.vnovel.json")])
        if not path:
            return
        with open(path, "w", encoding="utf-8") as f:
            json.dump(self.project, f, ensure_ascii=False, indent=1)
        self.project_path = path
        self.set_status(f"저장했어요: {os.path.basename(path)}")

    def open_project(self):
        path = filedialog.askopenfilename(filetypes=[("음성소설 프로젝트", "*.vnovel.json"),
                                                     ("JSON", "*.json")])
        if not path:
            return
        self.stop()
        with open(path, encoding="utf-8") as f:
            self.project = json.load(f)
        self.project_path = path
        self.project.setdefault("position", 0)
        self.refresh()
        self.autosave()
        pos = self.project["position"]
        if self.project.get("segments"):
            self.select(min(pos, len(self.project["segments"]) - 1))
        self.play_btn.config(text="▶ 이어 듣기" if pos > 0 else "▶ 재생")
        self.set_status(f"불러왔어요: {os.path.basename(path)} ({pos + 1}번째 문장부터)", 0)

    def export_mp3(self):
        segs = self.project["segments"]
        if not segs:
            messagebox.showinfo("음성소설", "먼저 글을 분석하세요.")
            return
        path = filedialog.asksaveasfilename(defaultextension=".mp3", filetypes=[("MP3", "*.mp3")])
        if not path:
            return
        self.stop()

        def run():
            try:
                n = len(segs)
                futures = [self.audio_future(i) for i in range(n)]
                with open(path, "wb") as out:
                    for i, f in enumerate(futures):
                        p = f.result()
                        if p:
                            with open(p, "rb") as src:
                                out.write(src.read())
                        self.post(self.set_status, f"MP3 만드는 중… {i + 1}/{n}", i + 1, n)
                self.post(self.set_status, f"MP3로 저장했어요: {os.path.basename(path)}")
            except Exception as e:
                self.post(self.fail, f"MP3 저장에 실패했어요: {e}")
        threading.Thread(target=run, daemon=True).start()


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
