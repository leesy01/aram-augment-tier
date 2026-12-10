"""전역 단축키 (게임 중에도 동작). Windows RegisterHotKey 사용."""
import ctypes
import ctypes.wintypes as wt
import threading

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

MODS = {"ALT": 0x1, "CTRL": 0x2, "CONTROL": 0x2, "SHIFT": 0x4, "WIN": 0x8}
MOD_NOREPEAT = 0x4000
WM_HOTKEY = 0x0312
WM_QUIT = 0x0012


def parse(text):
    """'Ctrl+Shift+F9' -> (mods, vk). 잘못된 값이면 None."""
    mods, vk = 0, None
    for part in [p.strip().upper() for p in str(text).split("+") if p.strip()]:
        if part in MODS:
            mods |= MODS[part]
        elif part.startswith("F") and part[1:].isdigit() and 1 <= int(part[1:]) <= 24:
            vk = 0x70 + int(part[1:]) - 1
        elif len(part) == 1 and part.isalnum():
            vk = ord(part)
        else:
            return None
    return (mods, vk) if vk else None


class Hotkey(threading.Thread):
    def __init__(self, text, callback):
        super().__init__(daemon=True)
        self.text = text
        self.callback = callback
        self.thread_id = None
        self.ok = False

    def run(self):
        self.thread_id = kernel32.GetCurrentThreadId()
        parsed = parse(self.text)
        if not parsed:
            print(f"[단축키] '{self.text}' 은(는) 올바른 단축키가 아니에요.")
            return
        mods, vk = parsed
        if not user32.RegisterHotKey(None, 1, mods | MOD_NOREPEAT, vk):
            print(f"[단축키] '{self.text}' 등록 실패 (다른 프로그램이 쓰는 중일 수 있어요)")
            return
        self.ok = True
        msg = wt.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_HOTKEY:
                try:
                    self.callback()
                except Exception as e:
                    print(f"[단축키 오류] {e}")
        user32.UnregisterHotKey(None, 1)

    def stop(self):
        if self.thread_id:
            user32.PostThreadMessageW(self.thread_id, WM_QUIT, 0, 0)
