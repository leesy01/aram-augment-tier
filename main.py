"""무작위 총력전: 아수라장 증강체 티어 오버레이.

실행:  python main.py
테스트: python main.py --test 스크린샷.png --champ ahri
"""
import argparse
import ctypes
import os
import queue
import sys
import threading
import time
import tkinter as tk

import config as config_mod
from matcher import AugmentMatcher
from opgg import OpggData

APP_DIR = config_mod.APP_DIR
CACHE_DIR = os.path.join(APP_DIR, "cache")


def set_dpi_aware():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def match_results(found, matcher, augments, threshold, failures=None):
    """found: [(x_ref, 글자)] -> [(x_ref, 이름, info)], 일치한 개수, 최고 점수
    failures 리스트를 주면 인식 실패한 (읽은 글자, 가장 비슷한 이름, 점수)를 담아줌."""
    results, matched, best = [], 0, 0.0
    for x, text in found:
        name, score = matcher.match(text, threshold)
        best = max(best, score)
        if name:
            matched += 1
            results.append((x, name, augments.get(name)))
        else:
            results.append((x, None, None))
            if failures is not None:
                failures.append((text, getattr(matcher, "last_candidate", None), score))
    return results, matched, best


DEBUG_DIR = os.path.join(APP_DIR, "debug")


def log_error(where):
    """오류 내용을 debug/errors.txt 에 남긴다 (pythonw 로 켜면 화면에 안 보이므로)."""
    import traceback
    try:
        os.makedirs(DEBUG_DIR, exist_ok=True)
        with open(os.path.join(DEBUG_DIR, "errors.txt"), "a", encoding="utf-8") as f:
            f.write(f"--- {time.strftime('%Y-%m-%d %H:%M:%S')} {where}\n{traceback.format_exc()}\n")
    except Exception:
        pass


def _thread_excepthook(args):
    import traceback
    try:
        os.makedirs(DEBUG_DIR, exist_ok=True)
        with open(os.path.join(DEBUG_DIR, "errors.txt"), "a", encoding="utf-8") as f:
            f.write(f"--- {time.strftime('%Y-%m-%d %H:%M:%S')} 스레드 {args.thread.name if args.thread else '?'} 죽음\n"
                    + "".join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback)) + "\n")
    except Exception:
        pass


threading.excepthook = _thread_excepthook
_logged_failures = set()


def log_failures(failures, band, champ):
    """'?'로 나온 카드를 debug 폴더에 기록 (같은 글자는 한 번만)."""
    new = [f for f in failures if f[0] not in _logged_failures]
    if not new:
        return
    os.makedirs(DEBUG_DIR, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    lines = []
    for text, cand, score in new:
        _logged_failures.add(text)
        lines.append(f"{stamp}\t{champ}\t읽은 글자='{text}'\t가장 비슷한 이름={cand}\t점수={score:.2f}")
        print(f"[인식 실패] {lines[-1]}")
    with open(os.path.join(DEBUG_DIR, "failures.txt"), "a", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    if band is not None:
        try:
            band.save(os.path.join(DEBUG_DIR, f"fail_{stamp}.png"))
        except Exception as e:
            print(f"[디버그 저장 실패] {e}")


class GameRecorder:
    """게임 중 증강 화면을 자동 저장 (나중에 인식 확인용). debug/game_날짜시간/ 에 화면 + log.txt."""

    MAX_SHOTS = 80

    def __init__(self):
        self.dir = None
        self.count = 0
        self.last_sig = None
        self.pending = None  # (저장할 시각, 설명)

    def new_game(self, champ):
        self.dir = os.path.join(DEBUG_DIR, time.strftime("game_%Y%m%d_%H%M%S") + f"_{champ}")
        self.count = 0
        self.last_sig = None
        self.pending = None

    def note(self, sig, desc, delay=0.8):
        """화면 결과가 바뀌면 잠시 뒤(배지가 그려진 다음) 저장 예약."""
        if self.dir is None or sig == self.last_sig:
            return
        self.last_sig = sig
        self.pending = (time.time() + delay, desc)

    def tick(self, grab):
        if self.pending and time.time() >= self.pending[0]:
            desc = self.pending[1]
            self.pending = None
            self.save(grab, desc)

    def save(self, grab, desc):
        if self.dir is None or self.count >= self.MAX_SHOTS:
            return
        try:
            img = grab()
        except Exception as e:
            print(f"[기록] 화면 캡처 실패: {e}")
            return
        self.count += 1
        name = time.strftime("%H%M%S") + f"_{self.count:02d}.png"
        path, log = os.path.join(self.dir, name), os.path.join(self.dir, "log.txt")

        def job():  # PNG 저장은 무거워서 뒤에서
            try:
                os.makedirs(self.dir, exist_ok=True)
                img.save(path, compress_level=1)
                with open(log, "a", encoding="utf-8") as f:
                    f.write(f"{name}\t{desc}\n")
            except Exception as e:
                print(f"[기록] 저장 실패: {e}")
        threading.Thread(target=job, daemon=True).start()


def describe(found, results, ok, n_cards):
    """기록용 한 줄: 카드별 읽은 글자 -> 이름(티어 점수)."""
    from opgg import TIER_LABELS
    parts = []
    for (x, text), (_, name, info) in zip(found, results):
        if name and info:
            parts.append(f"[{x:.0f}] '{text}' -> {name} ({TIER_LABELS.get(info['tier'], '?')} {info['performance']:.0f})")
        else:
            parts.append(f"[{x:.0f}] '{text}' -> ?")
    return f"카드 {n_cards}장 {'표시함' if ok else '표시 안 함(일치 부족)'} | " + " | ".join(parts)


class Worker(threading.Thread):
    """백그라운드: 챔피언 확인 -> op.gg 데이터 -> 화면 인식 -> 결과를 큐로 전달."""

    def __init__(self, cfg, data, out_q):
        super().__init__(daemon=True)
        self.cfg = cfg
        self.data = data
        self.q = out_q
        self.stop_flag = threading.Event()
        self.reload_flag = threading.Event()
        self.refresh_flag = threading.Event()
        self.capture_flag = threading.Event()  # 단축키로 지금 화면 저장
        self.rec = GameRecorder()
        self.status = "시작 중"
        self._fresh = None  # (op.gg 키, 최신 데이터) - 백그라운드 갱신 결과
        self._ingame = None  # 게임 중 구석에 띄울 글자
        self._cur_key = None  # 지금 게임의 op.gg 챔피언 키
        self._me = None
        self.beat = time.time()  # 반복할 때마다 갱신 — 오래 멈추면 화면 쪽에서 새 작업으로 바꾼다

    def _refresh_async(self, opgg_key):
        def job():
            data = self.data.get_augments(opgg_key, force=True)
            if data:
                self._fresh = (opgg_key, data)
        threading.Thread(target=job, daemon=True).start()

    def _load_build_async(self, opgg_key, champ_name):
        """아이템 빌드 + 아이콘을 뒤에서 받아 화면에 전달 (저장본 먼저, 그다음 최신)."""
        def post(build):
            if not build or self._cur_key != opgg_key:
                return
            rows = self.cfg.get("build_rows", 2)
            icons = {}
            for sec in ("start", "boots", "core"):
                for row in build.get(sec, [])[:rows]:
                    for it in row:
                        if it["id"] not in icons:
                            icons[it["id"]] = self.data.item_icon(it["id"])
            if self._cur_key == opgg_key:
                self.q.put(("build", {"name": champ_name, "build": build, "icons": icons}))

        def job():
            cached = self.data.get_cached_build(opgg_key)
            post(cached)
            if cached and not self.cfg.get("refresh_every_game", True):
                return
            fresh = self.data.get_build(opgg_key, force=True)
            if fresh and fresh != cached:
                post(fresh)
        threading.Thread(target=job, daemon=True).start()

    def set_status(self, s):
        if s != self.status:
            self.status = s
            self.q.put(("status", s))

    def run(self):
        try:
            import winrt  # noqa: F401
            from winrt import _winrt
            _winrt.init_apartment(_winrt.MTA)
        except Exception:
            pass
        from detector import AugmentDetector, Geometry
        from live_client import get_me

        detector = AugmentDetector(self.cfg)
        geo = Geometry(self.cfg, detector.monitors())
        self.q.put(("geometry", geo))

        champ, opgg_key, augments, matcher = None, None, {}, None
        last_champ_check = 0.0
        misses = 0
        showing = False

        def grab_full():
            from PIL import Image
            shot = detector._sct.grab({"left": int(geo.x), "top": int(geo.y),
                                       "width": int(geo.w), "height": int(geo.h)})
            return Image.frombytes("RGB", shot.size, shot.rgb)

        while not self.stop_flag.is_set():
            self.beat = time.time()
            try:
                if self.cfg.get("record_games", True):
                    if self.capture_flag.is_set():
                        self.capture_flag.clear()
                        if self.rec.dir is None:
                            self.rec.new_game(champ or "nochamp")
                        st = "증강 화면으로 인식 중" if showing else "증강 화면으로 인식 안 됨"
                        self.rec.save(grab_full, f"[수동 저장] {st}")
                        self.q.put(("toast", "화면 저장함"))
                    self.rec.tick(grab_full)
                if self.reload_flag.is_set():
                    self.reload_flag.clear()
                    geo = Geometry(self.cfg, detector.monitors())
                    self.q.put(("geometry", geo))
                if self.refresh_flag.is_set():
                    self.refresh_flag.clear()
                    if opgg_key:
                        self._refresh_async(opgg_key)

                # 백그라운드에서 받은 최신 데이터로 교체
                fresh = self._fresh
                if fresh and fresh[0] == opgg_key:
                    self._fresh = None
                    augments = fresh[1]
                    matcher = AugmentMatcher(augments.keys())
                    print(f"[op.gg] {opgg_key} 최신 티어로 갱신 완료")
                    last_champ_check = 0  # 상태 표시 갱신

                now = time.time()
                if now - last_champ_check > (1 if champ else 3):
                    last_champ_check = now
                    # 게임 시작 직후 구간이 끝나면 게임 시간은 더 물어볼 필요 없음
                    early_over = bool(champ and self._me and not self._me["early"])
                    me = get_me(need_time=not early_over)
                    c = me["champ"] if me else None
                    state = None
                    if me:
                        early = (not early_over and me["game_time"] is not None
                                 and me["game_time"] < self.cfg.get("build_early_seconds", 90))
                        state = {"dead": me["dead"], "items": tuple(me["items"]), "early": early}
                    if state != self._me:
                        self._me = state
                        self.q.put(("me", state))
                    if c != champ:
                        champ = c
                        augments, matcher = {}, None
                        self._cur_key = None
                        if c:
                            self.rec.new_game(c)
                        self.q.put(("build", None))
                        if champ:
                            opgg_key = self.data.champion_key(champ)
                            cached = self.data.get_cached(opgg_key)
                            if cached and self.cfg.get("refresh_every_game", True):
                                # 저장된 데이터로 바로 시작하고, 최신 데이터는 뒤에서 받기
                                augments = cached
                                self._refresh_async(opgg_key)
                            else:
                                self.set_status(f"{champ} 데이터 받는 중...")
                                augments = self.data.get_augments(
                                    opgg_key, force=self.cfg.get("refresh_every_game", True))
                                new_key = self.data.champion_key(champ)  # 챔피언 목록이 갱신됐을 수 있음
                                if new_key != opgg_key:
                                    opgg_key = new_key
                                    augments = augments or self.data.get_augments(opgg_key)
                            matcher = AugmentMatcher(augments.keys()) if augments else None
                            self._cur_key = opgg_key
                            if self.cfg.get("show_build", True):
                                self._load_build_async(opgg_key, self.data.champion_display_name(champ))
                        else:
                            opgg_key = None
                    if champ:
                        name = self.data.champion_display_name(champ)
                        self.set_status(f"게임 중: {name} (증강체 {len(augments)}개)" if augments
                                        else f"게임 중: {name} (op.gg 데이터 없음)")
                        ingame = f"증강 티어 ON · {name}" if augments else f"증강 티어 · {name} (op.gg 데이터 없음)"
                    else:
                        self.set_status("게임 대기 중")
                        ingame = None
                    if ingame != self._ingame:
                        self._ingame = ingame
                        self.q.put(("ingame", ingame))

                if not matcher:
                    if showing:
                        self.q.put(("results", []))
                        showing = False
                    self.stop_flag.wait(1.0)
                    continue

                try:
                    found = detector.scan(geo)
                except Exception as e:
                    print(f"[인식 오류] {e}")
                    found = []
                if found is None:  # 증강 선택 화면이 아님 (OCR 안 함)
                    if showing:
                        self.q.put(("results", []))
                        showing = False
                    misses = 0
                    self.stop_flag.wait(self.cfg["scan_interval_ms"] / 1000)
                    continue
                failures = []
                results, matched, best = match_results(found, matcher, augments, self.cfg["match_threshold"], failures)
                ok = matched >= 2 or (matched == 1 and best >= 0.85)
                if self.cfg.get("record_games", True):
                    sig = (detector.card_count, ok, tuple(n for _, n, _ in results))
                    self.rec.note(sig, describe(found, results, ok, detector.card_count))
                if ok:
                    if failures:
                        log_failures(failures, getattr(detector, "last_band", None), champ)
                    misses = 0
                    self.q.put(("results", results))
                    showing = True
                else:
                    misses += 1
                    if showing and misses >= 2:
                        self.q.put(("results", []))
                        showing = False
                self.stop_flag.wait(self.cfg["scan_interval_ms"] / 1000)
            except Exception:  # 한 번 오류가 나도 멈추지 않고 계속 (전에는 여기서 스레드가 죽어 화면이 굳었음)
                log_error("작업 반복 중 오류")
                if showing:
                    self.q.put(("results", []))
                    showing = False
                self.stop_flag.wait(1.0)


def make_tray_icon():
    from PIL import Image, ImageDraw, ImageFont
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.polygon([(6, 4), (58, 4), (58, 42), (32, 60), (6, 42)], fill="#EB9C00")
    try:
        font = ImageFont.truetype("malgunbd.ttf", 34)
    except Exception:
        font = ImageFont.load_default()
    d.text((32, 28), "A", fill="white", font=font, anchor="mm")
    return img


class App:
    def __init__(self):
        from overlay import Overlay
        self.cfg = config_mod.load()
        self.data = OpggData(CACHE_DIR, self.cfg["cache_hours"])
        self.root = tk.Tk()
        self.root.withdraw()
        self.overlay = Overlay(self.root)
        self.q = queue.Queue()
        self.worker = Worker(self.cfg, self.data, self.q)
        self.settings = None
        self.tray = None
        self._preview_until = 0
        self._preview_cfg = None
        self._results = []
        self._ingame = None
        self._geo = None
        self._startup_until = time.time() + 6  # 켤 때 6초간 '켜짐' 표시
        self._build = None        # {"name", "build", "icons"} - 지금 챔피언 추천 아이템
        self._me = None           # {"dead", "items", "early"} - 게임 속 내 상태
        self._build_manual = False   # 단축키로 직접 켬
        self._build_suppress = False  # 자동 표시 중 단축키로 숨김
        self._hotkey = None
        self._capture_hotkey = None
        self._toast_until = 0
        self._quitting = False
        self._last_restart = 0.0

    def start(self):
        self.worker.start()
        self._start_tray()
        self._start_hotkey()
        self.root.after(1500, self._notify_started)
        self.root.after(100, self._poll)
        self.root.mainloop()

    def _notify_started(self):
        try:
            self.tray.notify("게임에서 증강 선택 창이 뜨면 티어가 표시됩니다.\n"
                             "시계 옆 A 아이콘에서 설정/종료할 수 있어요.", "아수라장 증강체 티어 켜짐")
        except Exception as e:
            print(f"[알림 실패] {e}")

    # ---------- 추천 아이템 패널 ----------
    def _start_hotkey(self):
        from hotkey import Hotkey
        if self._hotkey:
            self._hotkey.stop()
            self._hotkey = None
        if self.cfg.get("show_build", True) and self.cfg.get("build_hotkey"):
            self._hotkey = Hotkey(self.cfg["build_hotkey"], lambda: self.q.put(("toggle_build", None)))
            self._hotkey.start()
        if self._capture_hotkey:
            self._capture_hotkey.stop()
            self._capture_hotkey = None
        if self.cfg.get("record_games", True) and self.cfg.get("capture_hotkey"):
            self._capture_hotkey = Hotkey(self.cfg["capture_hotkey"], self.worker.capture_flag.set)
            self._capture_hotkey.start()

    def _build_auto_visible(self):
        me = self._me
        return bool(self.cfg.get("build_auto", True) and me and (me["dead"] or me["early"]))

    def _build_visible(self):
        if not self.cfg.get("show_build", True) or not self._build:
            return False
        return self._build_manual or (self._build_auto_visible() and not self._build_suppress)

    def _toggle_build(self):
        if self._build_visible():
            self._build_manual = False
            self._build_suppress = self._build_auto_visible()
        else:
            self._build_manual = True
            self._build_suppress = False
        self._render()

    def _build_panel(self, cfg):
        hk = cfg.get("build_hotkey")
        hint = f"{hk}: 숨기기/보이기" if hk else ""
        if self._build:
            owned = set(self._me["items"]) if self._me else set()
            return dict(self._build, owned=owned, hint=hint)
        return None

    def _render(self):
        now = time.time()
        if self._preview_until > now:
            cfg = self._preview_cfg
            sample = [(605, "예시 프리즘", {"tier": 0, "performance": 95, "popular": 1}),
                      (960, "예시 골드", {"tier": 1, "performance": 90, "popular": 1}),
                      (1315, "예시 실버", {"tier": 3, "performance": 80, "popular": 1})]
            status = "증강 티어 ON · 미리보기" if cfg["show_status"] else None
            panel = None
            if cfg.get("show_build", True):
                panel = self._build_panel(cfg) or {
                    "name": "미리보기", "icons": {}, "owned": set(), "hint": "",
                    "build": {"start": [[{"id": 0}] * 2], "boots": [[{"id": 0}], [{"id": 0}]],
                              "core": [[{"id": 0}] * 3] * 3}}
            self.overlay.show(sample, cfg, status, panel)
            return
        status = None
        if self.cfg["show_status"]:
            if self._ingame:
                status = self._ingame
                if self._toast_until > now:
                    status += " · 화면 저장함"
            elif self._startup_until > now:
                status = "증강 티어 켜짐 · 게임 대기 중"
        panel = self._build_panel(self.cfg) if self._build_visible() else None
        self.overlay.show(self._results, self.cfg, status, panel)

    def _start_tray(self):
        import pystray
        menu = pystray.Menu(
            pystray.MenuItem(lambda item: self.worker.status, None, enabled=False),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("설정", lambda: self.q.put(("open_settings", None)), default=True),
            pystray.MenuItem("op.gg 데이터 새로고침", lambda: self.worker.refresh_flag.set()),
            pystray.MenuItem("종료", lambda: self.q.put(("quit", None))),
        )
        self.tray = pystray.Icon("aram_augment_tier", make_tray_icon(), "아수라장 증강체 티어", menu)
        self.tray.run_detached()

    WORKER_STUCK_SECONDS = 90

    def _poll(self):
        try:
            self._poll_queue()
        except Exception:
            log_error("화면 갱신 중 오류")
        try:
            self._watchdog()
        except Exception:
            log_error("작업 감시 중 오류")
        if not self._quitting:
            self.root.after(100, self._poll)

    def _watchdog(self):
        """작업 스레드가 죽었거나 오래 멈췄으면: 떠 있는 배지 · 패널을 지우고 새 작업을 시작한다."""
        w = self.worker
        if w.stop_flag.is_set() or (w.is_alive() and time.time() - w.beat < self.WORKER_STUCK_SECONDS):
            return
        if time.time() - self._last_restart < 60:   # 켜자마자 또 죽으면 1분에 한 번만 다시 시도
            return
        self._last_restart = time.time()
        why = "죽음" if not w.is_alive() else f"{time.time() - w.beat:.0f}초 멈춤"
        with open(os.path.join(DEBUG_DIR, "errors.txt"), "a", encoding="utf-8") as f:
            f.write(f"--- {time.strftime('%Y-%m-%d %H:%M:%S')} 작업 스레드 {why} → 새로 시작\n\n")
        self.worker = Worker(self.cfg, self.data, self.q)
        self._results, self._ingame, self._build, self._me = [], None, None, None
        self._build_manual = self._build_suppress = False
        self._render()
        self.worker.start()
        self._start_hotkey()                    # 수동 저장 단축키가 새 작업을 가리키게
        # 멈춘 쪽은 깨어나면 끝나게. 새 작업이 막 켜지는 순간 옛 작업이 끝나면 글자 인식(winrt)이 프로그램째 죽어서 10초 뒤에
        self.root.after(10000, w.stop_flag.set)

    def _poll_queue(self):
        try:
            while True:
                kind, val = self.q.get_nowait()
                if kind == "results":
                    self._results = val
                    self._render()
                elif kind == "ingame":
                    self._ingame = val
                    self._render()
                elif kind == "build":
                    self._build = val
                    if val is None:  # 게임 끝/챔피언 바뀜
                        self._build_manual = self._build_suppress = False
                    self._render()
                elif kind == "me":
                    was_auto = self._build_auto_visible()
                    self._me = val
                    if was_auto and not self._build_auto_visible():
                        self._build_suppress = False  # 다음 자동 표시 때는 다시 보이게
                    self._render()
                elif kind == "toast":
                    self._toast_until = time.time() + 2
                    self._render()
                    self.root.after(2100, self._render)
                elif kind == "toggle_build":
                    self._toggle_build()
                elif kind == "geometry":
                    self._geo = val
                    if not self._preview_until:
                        self.overlay.set_geometry(val)
                        self._render()
                elif kind == "status":
                    print(f"[상태] {val}")
                    if self.tray:
                        self.tray.title = f"아수라장 증강체 티어 - {val}"
                        self.tray.update_menu()
                elif kind == "open_settings":
                    self._open_settings()
                elif kind == "quit":
                    self._quit()
                    return
        except queue.Empty:
            pass
        now = time.time()
        if self._preview_until and now > self._preview_until:
            self._preview_until = 0
            if self._geo:
                self.overlay.set_geometry(self._geo)
            self._render()
        if self._startup_until and now > self._startup_until:
            self._startup_until = 0
            self._render()

    def _open_settings(self):
        from settings_window import SettingsWindow
        if self.settings and self.settings.win.winfo_exists():
            self.settings.win.lift()
            return
        self.settings = SettingsWindow(self.root, self.cfg, self._on_settings_saved, self._preview)

    def _on_settings_saved(self):
        self.data.max_age = self.cfg["cache_hours"] * 3600
        self.worker.reload_flag.set()
        self._start_hotkey()
        self._render()

    def _preview(self, tmp_cfg):
        """설정 창에서 '위치 미리보기': 예시 배지를 5초간 표시."""
        from detector import Geometry, new_mss
        with new_mss() as sct:
            geo = Geometry(tmp_cfg, sct.monitors)
        self.overlay.set_geometry(geo)
        self._preview_cfg = tmp_cfg
        self._preview_until = time.time() + 5
        self._render()

    def _quit(self):
        self._quitting = True
        self.worker.stop_flag.set()
        if self._hotkey:
            self._hotkey.stop()
        if self._capture_hotkey:
            self._capture_hotkey.stop()
        if self.tray:
            self.tray.stop()
        self.root.destroy()


# ---------------- 테스트 모드 ----------------
def run_test(image_path, champ_key, out_path):
    from PIL import Image, ImageDraw

    from detector import AugmentDetector, Geometry, ImageScreen
    from overlay import badge_text

    cfg = config_mod.load()
    pil = Image.open(image_path).convert("RGB")
    screen = ImageScreen(pil)
    geo = Geometry(dict(cfg, auto_resolution=False, game_x=0, game_y=0,
                        game_width=pil.width, game_height=pil.height), screen.monitors)

    det = AugmentDetector(cfg)
    det._sct = screen  # 실제 앱과 같은 scan() 경로로 이미지에서 읽기
    t = time.time()
    found = det.scan(geo)
    dt = time.time() - t
    if found is None:
        print("증강 선택 화면이 아님 (카드 테두리가 안 보임) → 실제 앱에서도 아무것도 표시 안 함")
        return
    print(f"증강 선택 화면 인식: 카드 {det.card_count}장")
    band = det.last_band
    x1, y1 = geo.to_screen(det.last_left, cfg["title_top"])
    x2, y2 = x1 + band.width, y1 + band.height
    data = OpggData(CACHE_DIR, cfg["cache_hours"])
    augments = data.get_augments(champ_key)
    matcher = AugmentMatcher(augments.keys())
    results, matched, best = match_results(found, matcher, augments, cfg["match_threshold"])
    print(f"인식 시간: {dt * 1000:.0f}ms, 카드 {len(found)}개 중 {matched}개 일치")
    for (x, text), (_, name, info) in zip(found, results):
        tier = badge_text(info, True)
        print(f"  x={x:.0f}  읽은 글자='{text}'  ->  {name}  {tier[0]} {tier[2]}")

    from badge_art import render_badge
    d = ImageDraw.Draw(pil)
    d.rectangle([x1, y1, x2, y2], outline="#00ff00")
    for x, name, info in results:
        sx, sy = geo.to_screen(x, cfg["badge_y"])
        letter, color, _ = badge_text(info, False)
        b = render_badge(letter, color, round(geo.s * cfg["badge_size"], 2))
        pil.paste(b, (round(sx - b.width / 2), round(sy - b.height / 2)), b)
    pil.save(out_path)
    print(f"결과 이미지: {out_path}")


def main():
    set_dpi_aware()
    ap = argparse.ArgumentParser()
    ap.add_argument("--test", help="스크린샷으로 인식 테스트")
    ap.add_argument("--champ", default="ahri", help="테스트용 op.gg 챔피언 키")
    ap.add_argument("--out", default=os.path.join(APP_DIR, "test_result.png"))
    args = ap.parse_args()
    if args.test:
        run_test(args.test, args.champ, args.out)
        return
    # 이미 켜져 있으면 하나 더 켜지 않기
    kernel32 = ctypes.windll.kernel32
    kernel32.CreateMutexW(None, False, "AramAugmentTier_SingleInstance")
    if kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
        ctypes.windll.user32.MessageBoxW(
            None, "아수라장 증강체 티어가 이미 켜져 있어요.\n시계 옆 A 아이콘을 확인해 주세요.",
            "아수라장 증강체 티어", 0x40)
        return
    App().start()


if __name__ == "__main__":
    if sys.stdout is None:  # pythonw 로 실행할 때
        sys.stdout = sys.stderr = open(os.devnull, "w")
    main()
