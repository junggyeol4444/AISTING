"""AISTING 방송 엔진 실행 화면 (tkinter)."""
from __future__ import annotations

import queue
import threading
import tkinter as tk
from dataclasses import fields
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk

from . import config as config_mod
from .brain import Brain
from .engine import Engine
from .obs import Obs
from .voice import training

LABELS = {
    "persona": ("캐릭터", {
        "name": "방송인 이름", "other_names": "별명들(쉼표로 구분)", "description": "캐릭터 설명",
        "speech_style": "말투", "likes": "좋아하는 것", "dislikes": "싫어하는 것",
        "taboo": "금지 주제", "background": "배경 이야기", "concept": "오늘 방송 컨셉",
        "extra_rules": "추가 규칙"}),
    "chat": ("채팅 플랫폼", {
        "chzzk_channel_id": "치지직 채널 ID(32자리)", "soop_bj_id": "SOOP 방송자 ID",
        "youtube_api_key": "유튜브 API 키", "youtube_channel_id": "유튜브 채널 ID(UC...)",
        "youtube_video_id": "유튜브 영상 ID(선택)", "twitch_channel": "트위치 채널 이름",
        "busy_threshold": "이 수보다 채팅이 쌓이면 골라 읽기", "visible_window": "화면에 보이는 채팅 수",
        "stale_seconds": "많을 때 넘길 오래된 채팅(초)", "banned_words": "무시할 단어(쉼표)"}),
    "brain": ("AI 두뇌", {
        "provider": "AI 종류(ollama/openai/anthropic)", "ollama_url": "Ollama 주소",
        "ollama_model": "Ollama 모델", "ollama_num_ctx": "Ollama 문맥 길이", "openai_base_url": "OpenAI 호환 주소",
        "openai_api_key": "OpenAI API 키", "openai_model": "OpenAI 모델",
        "anthropic_api_key": "Claude API 키", "anthropic_model": "Claude 모델",
        "anthropic_base_url": "Claude 주소", "max_reply_chars": "한 번에 말할 최대 글자",
        "temperature": "창의성(0~1.5)", "history_turns": "기억할 최근 대화 수",
        "history_max_chars": "최근 대화 기록 최대 글자 수",
        "output_banned_words": "말하면 안 되는 단어(쉼표, 기본 욕설은 자동)"}),
    "voice": ("목소리", {
        "engine": "목소리 종류(windows/gptsovits/none)", "windows_voice": "Windows 음성 이름(비우면 한국어)",
        "windows_rate": "Windows 말 빠르기(-10~10)", "gptsovits_url": "GPT-SoVITS 서버 주소",
        "gptsovits_ref_audio": "참조 음성 wav", "gptsovits_ref_text": "참조 음성 문장",
        "gptsovits_gpt_weights": "GPT 가중치(.ckpt)", "gptsovits_sovits_weights": "SoVITS 가중치(.pth)",
        "gptsovits_dir": "GPT-SoVITS 설치 폴더", "output_device": "출력 장치(예: CABLE Input)",
        "volume": "볼륨(0~2)"}),
    "obs": ("OBS", {
        "enabled": "OBS 자동 시작/종료 사용", "host": "주소", "port": "포트", "password": "비밀번호",
        "subtitle_source": "자막 텍스트 소스 이름(선택)", "scene_warmup": "워밍업 장면 이름(선택)",
        "scene_live": "본방송 장면 이름(선택)", "scene_ending": "마무리 장면 이름(선택)"}),
    "schedule": ("스케줄", {
        "auto_start": "(자동 모드 버튼으로 시작)", "days": "방송 요일(0=월 … 6=일, 쉼표)",
        "start_from": "시작 범위 처음(HH:MM)", "start_to": "시작 범위 끝(HH:MM)",
        "min_minutes": "최소 방송 시간(분)", "max_minutes": "최대 방송 시간(분)",
        "end_random_minutes": "종료 시각 랜덤 폭(분)", "end_on_quiet_minutes": "채팅 없으면 종료(분, 0=끔)",
        "hard_end_time": "무조건 끝낼 시각(HH:MM, 비우면 없음)", "idle_talk_seconds": "혼잣말 시작(조용한 초)",
        "wait_live_seconds": "채팅 연결 대기(초)", "warmup_seconds": "켜고 나서 워밍업(초)",
        "wind_down_minutes": "마무리 예고 후 끝내기까지(분)", "rest_day_chance": "가끔 쉬는 확률(0~1)"}),
    "notice": ("공지", {
        "discord_webhook": "디스코드 웹훅 주소", "notice_before_minutes": "시작 전 공지(분)",
        "end_notice": "종료 공지", "ai_text": "공지 문구를 AI가 매번 다르게"}),
}
SECRET = {"youtube_api_key", "openai_api_key", "anthropic_api_key", "password", "discord_webhook"}


class App(tk.Tk):
    def __init__(self, config_path: Path):
        super().__init__()
        self.title("AISTING 방송 엔진")
        self.geometry("980x720")
        self.config_path = config_path
        self.cfg = config_mod.load(config_path)
        self.events: queue.Queue = queue.Queue()
        self.engine: Engine | None = None
        self.engine_thread: threading.Thread | None = None
        self.vars: dict[tuple[str, str], tk.Variable] = {}
        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True)
        nb.add(self._broadcast_tab(nb), text="방송")
        nb.add(self._settings_tab(nb), text="설정")
        nb.add(self._voice_tab(nb), text="내 목소리 학습")
        self.protocol("WM_DELETE_WINDOW", self._close)
        self.after(150, self._poll)

    # ---------- 방송 탭 ----------
    def _broadcast_tab(self, parent):
        f = ttk.Frame(parent, padding=8)
        top = ttk.Frame(f)
        top.pack(fill="x")
        self.status = tk.StringVar(value="대기")
        ttk.Label(top, textvariable=self.status, font=("", 12, "bold")).pack(side="left")
        for text, cmd in [("즉시 정지", self._stop), ("마무리하고 끝내기", self._end),
                          ("자동 스케줄 모드", self._auto), ("지금 방송 시작", self._start_now),
                          ("시험 방송(OBS·플랫폼 없이)", self._start_test)]:
            ttk.Button(top, text=text, command=cmd).pack(side="right", padx=2)
        self.log = scrolledtext.ScrolledText(f, height=28, state="disabled", wrap="word")
        self.log.pack(fill="both", expand=True, pady=6)
        for tag, color in [("say", "#1a5fb4"), ("chat", "#333333"), ("error", "#c01c28"),
                           ("status", "#26a269"), ("log", "#777777")]:
            self.log.tag_config(tag, foreground=color)
        row = ttk.Frame(f)
        row.pack(fill="x")
        ttk.Label(row, text="시험 채팅  닉네임").pack(side="left")
        self.t_user = tk.StringVar(value="시청자1")
        ttk.Entry(row, textvariable=self.t_user, width=10).pack(side="left")
        ttk.Label(row, text="내용").pack(side="left")
        self.t_text = tk.StringVar()
        e = ttk.Entry(row, textvariable=self.t_text, width=50)
        e.pack(side="left", fill="x", expand=True)
        e.bind("<Return>", lambda _e: self._send_test())
        ttk.Label(row, text="후원").pack(side="left")
        self.t_don = tk.StringVar(value="0")
        ttk.Entry(row, textvariable=self.t_don, width=6).pack(side="left")
        ttk.Button(row, text="보내기", command=self._send_test).pack(side="left")
        row2 = ttk.Frame(f)
        row2.pack(fill="x", pady=4)
        ttk.Label(row2, text="운영자 지시").pack(side="left")
        self.order = tk.StringVar()
        e2 = ttk.Entry(row2, textvariable=self.order)
        e2.pack(side="left", fill="x", expand=True)
        e2.bind("<Return>", lambda _e: self._send_order())
        ttk.Button(row2, text="지시", command=self._send_order).pack(side="left")
        return f

    def _write(self, kind, text):
        prefix = {"say": "🗣 ", "chat": "💬 ", "error": "⚠ ", "status": "● ", "log": "· "}.get(kind, "")
        self.log.configure(state="normal")
        self.log.insert("end", prefix + text + "\n", kind)
        if int(self.log.index("end-1c").split(".")[0]) > 3000:
            self.log.delete("1.0", "500.0")
        self.log.see("end")
        self.log.configure(state="disabled")

    def _poll(self):
        try:
            while True:
                kind, text = self.events.get_nowait()
                self._write(kind, text)
        except queue.Empty:
            pass
        if self.engine is not None:
            st = self.engine.state
            s = self.engine.stats
            self.status.set(f"{st} · 받은 채팅 {s['received']} · 반응 {s['answered']} · 넘김 {s['skipped']}")
        self.after(150, self._poll)

    def _running(self):
        return self.engine_thread is not None and self.engine_thread.is_alive()

    def _launch(self, target_name, **kw):
        if self._running():
            messagebox.showinfo("AISTING", "이미 실행 중입니다.")
            return
        self._save_settings(quiet=True)
        self.engine = Engine(self.cfg, on_event=lambda k, t: self.events.put((k, t)))
        target = getattr(self.engine, target_name)
        self.engine_thread = threading.Thread(target=lambda: target(**kw), daemon=True)
        self.engine_thread.start()

    def _start_now(self):
        if self.cfg.obs.enabled and not messagebox.askyesno("AISTING", "OBS로 실제 방송을 켭니다. 진행할까요?"):
            return
        self._launch("run_broadcast")

    def _start_test(self):
        self._launch("run_broadcast", use_obs=False, use_sources=False)

    def _auto(self):
        if not messagebox.askyesno("AISTING", "스케줄에 맞춰 자동으로 방송을 켜고 끄는 모드를 시작할까요?"):
            return
        self._launch("run_forever")

    def _end(self):
        if self.engine:
            self.engine.end_broadcast()

    def _stop(self):
        if self.engine:
            self.engine.stop()

    def _send_test(self):
        if not self.engine or not self._running():
            messagebox.showinfo("AISTING", "먼저 방송(또는 시험 방송)을 시작하세요.")
            return
        text = self.t_text.get().strip()
        try:
            don = int(self.t_don.get() or 0)
        except ValueError:
            don = 0
        if text or don:
            self.engine.inject_chat(self.t_user.get().strip() or "시청자", text, don)
            self.t_text.set("")
            self.t_don.set("0")

    def _send_order(self):
        if self.engine and self._running():
            self.engine.instruct(self.order.get())
            self._write("log", "지시 전달: " + self.order.get())
            self.order.set("")

    # ---------- 설정 탭 ----------
    def _settings_tab(self, parent):
        outer = ttk.Frame(parent)
        canvas = tk.Canvas(outer, highlightthickness=0)
        sb = ttk.Scrollbar(outer, orient="vertical", command=canvas.yview)
        inner = ttk.Frame(canvas, padding=8)
        inner.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=inner, anchor="nw")
        canvas.configure(yscrollcommand=sb.set)
        canvas.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        wheel = lambda e: canvas.yview_scroll(int(-e.delta / 120), "units")
        canvas.bind("<Enter>", lambda e: canvas.bind_all("<MouseWheel>", wheel))   # 설정 화면 위에서만 스크롤
        canvas.bind("<Leave>", lambda e: canvas.unbind_all("<MouseWheel>"))
        bar = ttk.Frame(inner)
        bar.pack(fill="x", pady=(0, 6))
        for text, cmd in [("저장", self._save_settings), ("AI 연결 확인", self._check_ai),
                          ("목소리 들어보기", self._check_voice), ("출력 장치 목록", self._list_devices),
                          ("OBS 연결 확인", self._check_obs)]:
            ttk.Button(bar, text=text, command=cmd).pack(side="left", padx=2)
        for section, (title, labels) in LABELS.items():
            box = ttk.LabelFrame(inner, text=title, padding=6)
            box.pack(fill="x", pady=4)
            obj = getattr(self.cfg, section)
            for i, f in enumerate(fields(obj)):
                if f.name not in labels:
                    continue
                value = getattr(obj, f.name)
                ttk.Label(box, text=labels[f.name]).grid(row=i, column=0, sticky="w", padx=4, pady=1)
                if isinstance(value, bool):
                    var = tk.BooleanVar(value=value)
                    ttk.Checkbutton(box, variable=var).grid(row=i, column=1, sticky="w")
                else:
                    shown = ", ".join(map(str, value)) if isinstance(value, list) else str(value)
                    var = tk.StringVar(value=shown)
                    ttk.Entry(box, textvariable=var, width=70,
                              show="*" if f.name in SECRET else "").grid(row=i, column=1, sticky="we")
                self.vars[(section, f.name)] = var
            box.columnconfigure(1, weight=1)
        return outer

    def _save_settings(self, quiet=False):
        try:
            for (section, name), var in self.vars.items():
                obj = getattr(self.cfg, section)
                old = getattr(obj, name)
                raw = var.get()
                if isinstance(old, bool):
                    new = bool(raw)
                elif isinstance(old, int):
                    new = int(raw)
                elif isinstance(old, float):
                    new = float(raw)
                elif isinstance(old, list):
                    items = [x.strip() for x in str(raw).split(",") if x.strip()]
                    new = [int(x) for x in items] if name == "days" else items
                else:
                    new = str(raw).strip()
                setattr(obj, name, new)
            config_mod.save(self.cfg, self.config_path)
            if not quiet:
                messagebox.showinfo("AISTING", f"저장했습니다.\n{self.config_path.resolve()}")
        except Exception as e:
            messagebox.showerror("AISTING", f"설정 값이 잘못됐습니다: {e}")
            raise

    def _bg(self, title, fn):
        def run():
            try:
                result = fn()
                self.after(0, lambda: messagebox.showinfo(title, result))
            except Exception as e:
                msg = f"{type(e).__name__}: {e}"
                self.after(0, lambda: messagebox.showerror(title, msg))
        threading.Thread(target=run, daemon=True).start()

    def _check_ai(self):
        self._save_settings(quiet=True)
        self._bg("AI 연결 확인", lambda: "AI 응답:\n" + Brain(self.cfg.brain, self.cfg.persona).check())

    def _check_voice(self):
        self._save_settings(quiet=True)

        def run():
            from .voice.player import Player
            from .voice.tts import build_tts
            tts = build_tts(self.cfg.voice)
            try:
                problem = getattr(tts, "korean_problem", lambda: "")()
                if problem:
                    raise RuntimeError(problem)
                wav = tts.synthesize(f"안녕하세요, {self.cfg.persona.name}입니다. 목소리 잘 들리나요?")
                if not wav:
                    raise RuntimeError("음성이 만들어지지 않았습니다(소리 없음).")
                Player(self.cfg.voice.output_device, self.cfg.voice.volume).play(wav)
            finally:
                tts.close()
            return "재생했습니다. (출력 장치: " + (self.cfg.voice.output_device or "기본 스피커") + ")"
        self._bg("목소리 들어보기", run)

    def _list_devices(self):
        def run():
            from .voice.player import list_output_devices
            return "\n".join(list_output_devices())
        self._bg("출력 장치 목록", run)

    def _check_obs(self):
        self._save_settings(quiet=True)

        def run():
            o = Obs(self.cfg.obs)
            try:
                return "OBS 연결 성공. 현재 방송 중: " + ("예" if o.is_streaming() else "아니오")
            finally:
                o.close()
        self._bg("OBS 연결 확인", run)

    # ---------- 목소리 학습 탭 ----------
    def _voice_tab(self, parent):
        f = ttk.Frame(parent, padding=10)
        ttk.Label(f, text="① 문장 녹음 → ② GPT-SoVITS에서 학습 → ③ 학습 결과 연결", font=("", 11, "bold")).pack(anchor="w")
        ttk.Label(f, text="GPT-SoVITS(통합 패키지)를 먼저 설치하고, 설정 탭의 'GPT-SoVITS 설치 폴더'를 채우세요. "
                          "학습에는 NVIDIA 그래픽카드가 필요합니다.", wraplength=900).pack(anchor="w", pady=4)
        self.rec_idx = 0
        self.rec_dir = training.dataset_dir(self.cfg.data_dir)
        box = ttk.LabelFrame(f, text="① 녹음", padding=8)
        box.pack(fill="x", pady=6)
        self.rec_label = tk.StringVar()
        ttk.Label(box, textvariable=self.rec_label, font=("", 14), wraplength=880).pack(anchor="w", pady=6)
        row = ttk.Frame(box)
        row.pack(fill="x")
        ttk.Button(row, text="◀ 이전", command=lambda: self._rec_move(-1)).pack(side="left")
        ttk.Button(row, text="● 녹음(6초)", command=self._rec_now).pack(side="left", padx=4)
        ttk.Button(row, text="다음 ▶", command=lambda: self._rec_move(1)).pack(side="left")
        ttk.Button(row, text="방송 녹음 파일 추가(긴 음성)", command=self._add_audio).pack(side="left", padx=12)
        self.rec_info = tk.StringVar()
        ttk.Label(box, textvariable=self.rec_info).pack(anchor="w", pady=4)
        box2 = ttk.LabelFrame(f, text="② 학습 (GPT-SoVITS 화면에서 진행)", padding=8)
        box2.pack(fill="x", pady=6)
        ttk.Button(box2, text="학습 화면 열기", command=self._open_webui).pack(anchor="w")
        self.train_info = tk.StringVar(value="")
        ttk.Label(box2, textvariable=self.train_info, wraplength=900, justify="left").pack(anchor="w", pady=4)
        box3 = ttk.LabelFrame(f, text="③ 연결", padding=8)
        box3.pack(fill="x", pady=6)
        ttk.Button(box3, text="학습 결과 자동 연결", command=self._connect_trained).pack(side="left")
        ttk.Button(box3, text="음성 서버 켜기", command=self._start_api).pack(side="left", padx=6)
        self._rec_move(0)
        return f

    def _rec_move(self, d):
        self.rec_idx = max(0, min(len(training.SCRIPT) - 1, self.rec_idx + d))
        done = sum((self.rec_dir / f"{i:03d}.wav").exists() for i in range(len(training.SCRIPT)))
        mark = "✔ 녹음됨" if (self.rec_dir / f"{self.rec_idx:03d}.wav").exists() else ""
        self.rec_label.set(f"[{self.rec_idx + 1}/{len(training.SCRIPT)}] {training.SCRIPT[self.rec_idx]}  {mark}")
        self.rec_info.set(f"녹음 완료 {done}/{len(training.SCRIPT)} · 저장 폴더: {self.rec_dir.resolve()}")

    def _rec_now(self):
        self.rec_info.set("녹음 중... 문장을 읽어주세요")

        def run():
            try:
                sec = training.record_line(self.rec_dir / f"{self.rec_idx:03d}.wav", 6.0)
                training.write_transcript(self.rec_dir)
                self.after(0, lambda: (self._rec_move(1), self.rec_info.set(
                    self.rec_info.get() + f" · 방금 녹음 {sec:.1f}초")))
            except Exception as e:
                msg = str(e)
                self.after(0, lambda: messagebox.showerror("녹음", msg))
        threading.Thread(target=run, daemon=True).start()

    def _add_audio(self):
        files = filedialog.askopenfilenames(filetypes=[("음성", "*.wav *.mp3 *.flac *.m4a"), ("모두", "*.*")])
        if files:
            n = training.add_audio_files(self.rec_dir, list(files))
            messagebox.showinfo("AISTING", f"{n}개 파일을 넣었습니다.\n{(self.rec_dir / 'long_audio').resolve()}")

    def _open_webui(self):
        self._save_settings(quiet=True)
        lst = training.write_transcript(self.rec_dir)
        self.train_info.set(
            "GPT-SoVITS 화면에서:\n"
            f" · 실험 이름 아무거나 입력\n"
            f" · '텍스트 레이블 파일(.list)' 칸에: {lst.resolve()}\n"
            f" · '오디오 폴더' 칸에: {self.rec_dir.resolve()}\n"
            " · 1A 데이터 준비 → 1B 학습(SoVITS, GPT 둘 다) 순서로 버튼 클릭\n"
            " · 긴 방송 녹음을 넣었다면 먼저 0번 탭에서 long_audio 폴더를 자르기·받아쓰기 하세요.")
        try:
            training.launch_webui(self.cfg.voice.gptsovits_dir)
        except Exception as e:
            messagebox.showerror("AISTING", str(e))

    def _connect_trained(self):
        try:
            gpt, sov = training.newest_weights(self.cfg.voice.gptsovits_dir)
            ref, text = training.pick_reference(self.rec_dir)
        except Exception as e:
            messagebox.showerror("AISTING", str(e))
            return
        v = self.cfg.voice
        v.gptsovits_gpt_weights, v.gptsovits_sovits_weights = gpt, sov
        v.gptsovits_ref_audio, v.gptsovits_ref_text = ref, text
        v.engine = "gptsovits"
        for name in ("gptsovits_gpt_weights", "gptsovits_sovits_weights", "gptsovits_ref_audio",
                     "gptsovits_ref_text", "engine"):
            self.vars[("voice", name)].set(getattr(v, name))
        config_mod.save(self.cfg, self.config_path)
        messagebox.showinfo("AISTING", f"연결했습니다.\nGPT: {gpt}\nSoVITS: {sov}\n참조: {text}\n\n"
                                       "'음성 서버 켜기' 후 설정 탭에서 '목소리 들어보기'로 확인하세요.")

    def _start_api(self):
        try:
            training.launch_api(self.cfg.voice.gptsovits_dir)
            messagebox.showinfo("AISTING", "음성 서버를 켰습니다. 준비되는 데 1분 정도 걸릴 수 있습니다.")
        except Exception as e:
            messagebox.showerror("AISTING", str(e))

    def _close(self):
        if self._running() and not messagebox.askyesno("AISTING", "방송 엔진이 실행 중입니다. 끌까요?"):
            return
        if self.engine:
            self.engine.stop()
        self.destroy()


def main(config_path: str | None = None, auto: bool = False) -> None:
    app = App(Path(config_path) if config_path else config_mod.DEFAULT_PATH)
    if auto:   # --auto-gui: 확인 창 없이 바로 스케줄 자동 모드 (자동모드 실행 파일용)
        app.after(1000, lambda: app._launch("run_forever"))
    app.mainloop()
