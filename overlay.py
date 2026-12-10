"""게임 위에 띄우는 투명 오버레이 (클릭 통과, 항상 위)."""
import ctypes
import tkinter as tk

from opgg import TIER_COLORS, TIER_LABELS

TRANSPARENT = "#010203"

GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TOPMOST = 0x00000008

user32 = ctypes.windll.user32


def badge_text(info, show_score):
    if info is None:
        return "?", "#555555", ""
    if info.get("popular", 0) <= 0:
        return "-", "#424254", "데이터 부족"
    tier = info["tier"]
    sub = f"{info['performance']:.0f}점" if show_score else ""
    return TIER_LABELS.get(tier, "?"), TIER_COLORS.get(tier, "#555555"), sub


class Overlay:
    def __init__(self, root):
        self.root = root
        self.win = tk.Toplevel(root)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.configure(bg=TRANSPARENT)
        self.win.attributes("-transparentcolor", TRANSPARENT)
        self.canvas = tk.Canvas(self.win, bg=TRANSPARENT, highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self.geo = None
        self._icons = {}  # (경로, 크기) -> PhotoImage (지워지지 않게 보관)
        self.win.update_idletasks()
        self._make_click_through()
        self.win.withdraw()
        self._visible = False

    def _make_click_through(self):
        hwnd = user32.GetParent(self.win.winfo_id()) or self.win.winfo_id()
        style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        style |= WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE | WS_EX_TOPMOST
        user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style)

    def set_geometry(self, geo):
        self.geo = geo
        self.win.geometry(f"{int(geo.w)}x{int(geo.h)}+{int(geo.x)}+{int(geo.y)}")

    def _draw_badge(self, cx, cy, letter, color, sub, name, size):
        c = self.canvas
        w, h = 46 * size, 52 * size
        # op.gg 배지 모양 (아래가 뾰족한 방패)
        pts = [cx - w / 2, cy - h / 2, cx + w / 2, cy - h / 2,
               cx + w / 2, cy + h * 0.28, cx, cy + h / 2, cx - w / 2, cy + h * 0.28]
        c.create_polygon(pts, fill=color, outline="#111111", width=max(1, int(2 * size)))
        c.create_text(cx, cy - h * 0.05, text=letter, fill="white",
                      font=("Malgun Gothic", int(20 * size), "bold"))
        extra = [t for t in (sub, name) if t]
        if extra:
            txt = "  ".join(extra)
            ty = cy + h / 2 + 12 * size
            tid = c.create_text(cx, ty, text=txt, fill="white", font=("Malgun Gothic", int(10 * size), "bold"))
            bx = c.bbox(tid)
            if bx:
                r = c.create_rectangle(bx[0] - 4, bx[1] - 2, bx[2] + 4, bx[3] + 2, fill="#111111", outline="")
                c.tag_lower(r, tid)

    def _draw_status(self, text, cfg):
        """화면 구석에 작게 '켜져 있음' 표시."""
        c = self.canvas
        s = self.geo.s
        x, y = cfg["status_x"] * s, cfg["status_y"] * s
        font = ("Malgun Gothic", max(8, int(10 * s)), "bold")
        tid = c.create_text(x + 18 * s, y, text=text, fill="white", font=font, anchor="nw")
        bx = c.bbox(tid)
        if not bx:
            return
        h = bx[3] - bx[1]
        r = c.create_rectangle(x, bx[1] - 3 * s, bx[2] + 8 * s, bx[3] + 3 * s, fill="#1a1a1a", outline="#3a3a3a")
        d = 8 * s
        dot = c.create_oval(x + 6 * s, bx[1] + (h - d) / 2, x + 6 * s + d, bx[1] + (h + d) / 2,
                            fill="#2ecc71", outline="")
        c.tag_lower(r, tid)
        c.tag_raise(dot)

    def _icon(self, path, size):
        key = (path, size)
        if key not in self._icons:
            from PIL import Image, ImageTk
            try:
                img = Image.open(path).convert("RGB").resize((size, size), Image.LANCZOS)
                self._icons[key] = ImageTk.PhotoImage(img, master=self.win)
            except Exception:
                self._icons[key] = None
        return self._icons[key]

    def _draw_build(self, panel, cfg):
        """추천 아이템 패널. panel: {"name", "build", "icons", "owned", "hint"}"""
        c = self.canvas
        s = self.geo.s * cfg["build_size"]
        x0, y0 = cfg["build_x"] * self.geo.s, cfg["build_y"] * self.geo.s
        icon = int(30 * s)
        gap = int(4 * s)
        label_w = int(44 * s)
        pad = int(8 * s)
        font = ("Malgun Gothic", max(8, int(10 * s)), "bold")
        small = ("Malgun Gothic", max(7, int(8 * s)))
        build, icons, owned = panel["build"], panel["icons"], panel["owned"]
        rows_n = cfg.get("build_rows", 2)

        rows = []  # (라벨, [아이템 묶음]) - 묶음 사이엔 '/' 표시
        if build.get("start"):
            rows.append(("시작", [build["start"][0]]))
        if build.get("boots"):
            rows.append(("신발", [b for b in build["boots"][:2]]))
        for i, core in enumerate(build.get("core", [])[:rows_n]):
            rows.append(("핵심" if rows_n == 1 else f"핵심{i + 1}", [core]))
        if not rows:
            return

        ids = []
        y = y0 + pad
        title = c.create_text(x0 + pad, y, text=f"추천 아이템 · {panel['name']}", fill="#f0c040",
                              font=font, anchor="nw")
        ids.append(title)
        y = c.bbox(title)[3] + gap
        right = c.bbox(title)[2]
        for label, groups in rows:
            ids.append(c.create_text(x0 + pad, y + icon / 2, text=label, fill="#cccccc", font=small, anchor="w"))
            x = x0 + pad + label_w
            for gi, group in enumerate(groups):
                if gi:
                    ids.append(c.create_text(x + gap, y + icon / 2, text="/", fill="#888888", font=font))
                    x += gap * 3
                for it in group:
                    path = icons.get(it["id"])
                    img = self._icon(path, icon) if path else None
                    if img:
                        ids.append(c.create_image(x, y, image=img, anchor="nw"))
                    else:
                        ids.append(c.create_rectangle(x, y, x + icon, y + icon, fill="#333333", outline=""))
                    if it["id"] in owned:  # 이미 산 아이템
                        ids.append(c.create_rectangle(x, y, x + icon, y + icon, outline="#2ecc71",
                                                      width=max(2, int(2 * s))))
                        ids.append(c.create_text(x + icon - 2, y + icon - 1, text="✔", fill="#2ecc71",
                                                 font=("Malgun Gothic", max(8, int(10 * s)), "bold"), anchor="se"))
                    x += icon + gap
            right = max(right, x)
            y += icon + gap
        if panel.get("hint"):
            h = c.create_text(x0 + pad, y + gap / 2, text=panel["hint"], fill="#888888", font=small, anchor="nw")
            ids.append(h)
            right = max(right, c.bbox(h)[2])
            y = c.bbox(h)[3]
        bg = c.create_rectangle(x0, y0, right + pad, y + pad, fill="#141414", outline="#3a3a3a")
        c.tag_lower(bg)

    def show(self, results, cfg, status=None, build=None):
        """results: [(x_ref, 증강체이름 or None, info or None)], status: 구석에 띄울 상태 글자,
        build: 추천 아이템 패널 정보 (없으면 숨김)"""
        if self.geo is None:
            return
        self.canvas.delete("all")
        if not results and not status and not build:
            if self._visible:
                self.win.withdraw()
                self._visible = False
            return
        if status:
            self._draw_status(status, cfg)
        if build:
            self._draw_build(build, cfg)
        size = cfg["badge_size"] * self.geo.s
        for x_ref, name, info in results:
            sx, sy = self.geo.to_screen(x_ref, cfg["badge_y"])
            letter, color, sub = badge_text(info, cfg["show_score"])
            shown_name = (name or "인식 실패") if cfg["show_name"] else ""
            self._draw_badge(sx - self.geo.x, sy - self.geo.y, letter, color, sub, shown_name, size)
        if not self._visible:
            self.win.deiconify()
            self._make_click_through()
            self._visible = True
        self.win.lift()
        self.win.attributes("-topmost", True)
