"""설정 창."""
import tkinter as tk
from tkinter import messagebox, ttk

import config as config_mod

FIELDS = [
    ("게임 화면", None, None),
    ("monitor", "모니터 번호 (1 = 주 모니터)", int),
    ("auto_resolution", "해상도 자동 (모니터 전체 사용)", bool),
    ("game_width", "직접 입력: 가로 해상도", int),
    ("game_height", "직접 입력: 세로 해상도", int),
    ("game_x", "직접 입력: 게임 창 왼쪽 위치 X", int),
    ("game_y", "직접 입력: 게임 창 위쪽 위치 Y", int),
    ("배지 표시", None, None),
    ("badge_y", "배지 세로 위치 (1080 기준, 클수록 아래)", int),
    ("badge_size", "배지 크기 배율", float),
    ("show_score", "op.gg 점수도 표시", bool),
    ("show_name", "인식한 증강체 이름도 표시", bool),
    ("켜짐 표시", None, None),
    ("show_status", "게임 중 화면 구석에 '켜짐' 표시", bool),
    ("status_x", "표시 가로 위치 (왼쪽에서부터)", int),
    ("status_y", "표시 세로 위치 (위에서부터)", int),
    ("추천 아이템", None, None),
    ("show_build", "추천 아이템 패널 사용", bool),
    ("build_auto", "게임 시작 직후 / 죽어 있을 때 자동 표시", bool),
    ("build_early_seconds", "게임 시작 후 자동 표시 시간 (초)", int),
    ("build_hotkey", "켜기/끄기 단축키 (예: F9, Ctrl+B)", str),
    ("build_rows", "핵심 빌드 몇 개까지 보여줄지", int),
    ("build_x", "패널 가로 위치 (왼쪽에서부터)", int),
    ("build_y", "패널 세로 위치 (위에서부터)", int),
    ("build_size", "패널 크기 배율", float),
    ("인식", None, None),
    ("title_top", "제목 영역 위쪽 (1080 기준)", int),
    ("title_bottom", "제목 영역 아래쪽 (1080 기준)", int),
    ("match_threshold", "이름 일치 기준 (0.4~0.9)", float),
    ("scan_interval_ms", "화면 읽는 간격 (ms)", int),
    ("refresh_every_game", "게임 시작할 때마다 최신 티어 받기", bool),
    ("cache_hours", "op.gg 데이터 갱신 주기 (시간)", int),
]


class SettingsWindow:
    def __init__(self, root, cfg, on_save, on_preview):
        self.cfg = cfg
        self.on_save = on_save
        self.on_preview = on_preview
        self.win = tk.Toplevel(root)
        self.win.title("아수라장 증강체 티어 - 설정")
        self.win.attributes("-topmost", True)
        self.win.resizable(False, False)
        self.vars = {}
        frm = ttk.Frame(self.win, padding=12)
        frm.pack(fill="both", expand=True)
        row = 0
        for key, label, typ in FIELDS:
            if typ is None:
                ttk.Label(frm, text=key, font=("Malgun Gothic", 10, "bold")).grid(
                    row=row, column=0, columnspan=2, sticky="w", pady=(10 if row else 0, 2))
            elif typ is bool:
                v = tk.BooleanVar(value=bool(cfg[key]))
                ttk.Checkbutton(frm, text=label, variable=v).grid(row=row, column=0, columnspan=2, sticky="w")
                self.vars[key] = (v, typ)
            else:
                ttk.Label(frm, text=label).grid(row=row, column=0, sticky="w", padx=(0, 10))
                v = tk.StringVar(value=str(cfg[key]))
                ttk.Entry(frm, textvariable=v, width=10).grid(row=row, column=1, sticky="e")
                self.vars[key] = (v, typ)
            row += 1
        btns = ttk.Frame(frm)
        btns.grid(row=row, column=0, columnspan=2, pady=(14, 0), sticky="e")
        ttk.Button(btns, text="위치 미리보기", command=self.preview).pack(side="left", padx=4)
        ttk.Button(btns, text="기본값", command=self.reset).pack(side="left", padx=4)
        ttk.Button(btns, text="저장", command=self.save).pack(side="left", padx=4)

    def _collect(self):
        new = dict(self.cfg)
        for key, (v, typ) in self.vars.items():
            try:
                new[key] = typ(v.get())
            except ValueError:
                raise ValueError(f"'{key}' 값이 올바르지 않습니다: {v.get()}")
        return new

    def preview(self):
        try:
            self.on_preview(self._collect())
        except ValueError as e:
            messagebox.showerror("설정", str(e), parent=self.win)

    def reset(self):
        for key, (v, typ) in self.vars.items():
            v.set(config_mod.DEFAULTS[key] if typ is bool else str(config_mod.DEFAULTS[key]))

    def save(self):
        try:
            new = self._collect()
        except ValueError as e:
            messagebox.showerror("설정", str(e), parent=self.win)
            return
        self.cfg.clear()
        self.cfg.update(new)
        config_mod.save(self.cfg)
        self.on_save()
        self.win.destroy()
