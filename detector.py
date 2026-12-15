"""화면에서 증강체 선택 카드 제목을 읽어 증강체를 알아내기 (Windows 기본 OCR)."""
import asyncio

import mss
from PIL import Image, ImageChops, ImageStat
from winrt.windows.globalization import Language
from winrt.windows.graphics.imaging import BitmapAlphaMode, BitmapPixelFormat, SoftwareBitmap
from winrt.windows.media.ocr import OcrEngine
from winrt.windows.storage.streams import DataWriter

REF_W, REF_H = 1920, 1080

# 증강 카드 테두리(밝은 세로 기둥)가 있는 가로 위치 (1920x1080 기준).
# 카드 폭 320, 간격 48 → 4장일 때는 3장 배치보다 양쪽으로 184씩 넓어짐 (실제 4장 스크린샷으로 확인).
CARD_EDGES = [(432, 452), (732, 751), (800, 820), (1100, 1119), (1168, 1188), (1468, 1487)]
WIDE = 184
CARD_LAYOUTS = {
    3: CARD_EDGES,
    4: [(a - WIDE, b - WIDE) for a, b in CARD_EDGES[:4]] + [(a + WIDE, b + WIDE) for a, b in CARD_EDGES[2:]],
}


def new_mss():
    return mss.MSS() if hasattr(mss, "MSS") else mss.mss()


class ImageScreen:
    """스크린샷 이미지를 화면처럼 캡처 (테스트 모드용, mss와 같은 모양)."""

    class _Shot:
        def __init__(self, img):
            self.size, self.rgb = img.size, img.tobytes()

    def __init__(self, img):
        self.img = img.convert("RGB")
        m = {"left": 0, "top": 0, "width": self.img.width, "height": self.img.height}
        self.monitors = [m, m]

    def grab(self, r):
        return self._Shot(self.img.crop((r["left"], r["top"], r["left"] + r["width"], r["top"] + r["height"])))


class Geometry:
    """1920x1080 기준 좌표 <-> 실제 화면 좌표 변환. 롤 UI는 높이 기준으로 커지고 가로 중앙 정렬됨."""

    def __init__(self, cfg, monitors):
        if cfg["auto_resolution"]:
            idx = cfg["monitor"] if 0 < cfg["monitor"] < len(monitors) else 1
            m = monitors[idx]
            self.x, self.y, self.w, self.h = m["left"], m["top"], m["width"], m["height"]
        else:
            self.x, self.y = cfg["game_x"], cfg["game_y"]
            self.w, self.h = cfg["game_width"], cfg["game_height"]
        self.s = self.h / REF_H

    def to_screen(self, xr, yr):
        return (self.x + self.w / 2 + (xr - REF_W / 2) * self.s, self.y + yr * self.s)

    def to_ref(self, xs, ys):
        return ((xs - self.x - self.w / 2) / self.s + REF_W / 2, (ys - self.y) / self.s)


class OcrReader:
    def __init__(self):
        self.engine = OcrEngine.try_create_from_language(Language("ko"))
        if self.engine is None:
            raise RuntimeError("Windows 한국어 OCR을 사용할 수 없습니다. (설정 > 언어에서 한국어 설치 필요)")

    async def _recognize(self, img):
        w, h = img.size
        dw = DataWriter()
        dw.write_bytes(img.convert("RGBA").tobytes("raw", "BGRA"))
        bmp = SoftwareBitmap.create_copy_from_buffer(
            dw.detach_buffer(), BitmapPixelFormat.BGRA8, w, h, BitmapAlphaMode.PREMULTIPLIED)
        res = await self.engine.recognize_async(bmp)
        words = []
        for line in res.lines:
            for wd in line.words:
                r = wd.bounding_rect
                words.append((wd.text, r.x, r.y, r.width, r.height))
        return words

    def read(self, img):
        # 이벤트 루프를 매번 새로 만들지 않고 재사용 (스레드마다 하나)
        loop = getattr(self, "_loop", None)
        if loop is None or loop.is_closed():
            loop = self._loop = asyncio.new_event_loop()
        # 글자 인식이 끝나지 않고 매달리면 작업 전체가 멈추므로 5초 넘으면 포기 (그 화면은 다음 차례에 다시 읽음)
        return loop.run_until_complete(asyncio.wait_for(self._recognize(img), 5))


class AugmentDetector:
    def __init__(self, cfg):
        self.cfg = cfg
        self.ocr = OcrReader()
        self._sct = None
        self._last_title = None   # 마지막으로 OCR한 제목 영역 (작게 줄인 흑백)
        self._last_found = None   # 그때 결과 (화면이 그대로면 OCR 생략하고 재사용)
        self.ocr_count = 0
        self._reuse = 0
        self.card_count = 0
        self.last_band = None
        self.last_left = 0

    def _grab(self, geo):
        """테두리 확인용 윗부분 + 제목 영역을 한 번에 캡처."""
        if self._sct is None:
            self._sct = new_mss()
        c = self.cfg
        top = min(c["frame_top"], c["title_top"])
        x1, y1 = geo.to_screen(c["title_left"] - WIDE, top)  # 4장 배치까지 들어가게 넓게
        x2, y2 = geo.to_screen(c["title_right"] + WIDE, c["title_bottom"])
        x1, y1, x2, y2 = int(x1), int(y1), int(x2), int(y2)
        # 좁은 화면(4:3 등)에선 넓힌 영역이 게임 화면 밖으로 나갈 수 있음 → 화면 안만 캡처하고 나머지는 검게 채움
        cx1, cx2 = max(x1, geo.x), min(x2, geo.x + geo.w)
        cy1, cy2 = max(y1, geo.y), min(y2, geo.y + geo.h)
        img = Image.new("RGB", (max(1, x2 - x1), max(1, y2 - y1)))
        if cx2 > cx1 and cy2 > cy1:
            shot = self._sct.grab({"left": cx1, "top": cy1, "width": cx2 - cx1, "height": cy2 - cy1})
            img.paste(Image.frombytes("RGB", shot.size, shot.rgb), (cx1 - x1, cy1 - y1))
        return img, top

    def frames_visible(self, img, scale, top_ref):
        """증강 선택 카드 테두리가 보이면 카드 장수(3 또는 4), 아니면 0. (OCR보다 수백 배 가벼운 사전 확인)
        img 왼쪽 끝은 기준좌표 title_left - WIDE."""
        c = self.cfg
        g = img.convert("L")
        y0 = int((c["frame_top"] - top_ref) * scale)
        y1 = y0 + max(4, int(c["frame_height"] * scale))
        left = c["title_left"] - WIDE
        for n in (4, 3):
            edges = CARD_LAYOUTS[n]
            need = c["frame_min_hits"] + (len(edges) - len(CARD_EDGES))  # 3장: 6개 중 5, 4장: 8개 중 7
            hits = 0
            for i, (a, b) in enumerate(edges):
                if hits + (len(edges) - i) < need:
                    break  # 남은 걸 다 맞혀도 모자람
                # 카드 안쪽(왼쪽 테두리면 오른쪽, 오른쪽 테두리면 왼쪽)은 어두운 남색이어야 함
                # → 흰 배경 같은 밝은 화면을 증강 화면으로 착각하지 않게
                ix = int((((b + 35) if i % 2 == 0 else (a - 35)) - left) * scale)
                if not (0 <= ix < g.width) or ImageStat.Stat(g.crop((ix, y0, ix + 1, y1))).mean[0] > 90:
                    continue
                xa = int((a - left) * scale)
                xb = int((b - left) * scale)
                for x in range(max(0, xa), min(g.width - 1, xb) + 1, 2):
                    st = ImageStat.Stat(g.crop((x, y0, x + 1, y1)))
                    if st.mean[0] > 90 and st.stddev[0] < 30:
                        hits += 1
                        break
            if hits >= need:
                return n
        return 0

    def title_band(self, img, scale, top_ref):
        """증강 화면이면 (제목 영역 이미지, 그 왼쪽 끝 기준좌표, 카드 장수), 아니면 None."""
        n = self.frames_visible(img, scale, top_ref)
        if not n:
            return None
        c = self.cfg
        y = int((c["title_top"] - top_ref) * scale)
        if n == 4:
            return img.crop((0, y, img.width, img.height)), c["title_left"] - WIDE, n
        x1 = int(WIDE * scale)
        x2 = int((WIDE + c["title_right"] - c["title_left"]) * scale)
        return img.crop((x1, y, min(img.width, x2), img.height)), c["title_left"], n

    def monitors(self):
        if self._sct is None:
            self._sct = new_mss()
        return self._sct.monitors

    def detect_image(self, band, scale, left, n_cards):
        """band: 제목 영역 이미지(PIL), scale: 화면 배율(높이/1080), left: band 왼쪽 끝 기준좌표, n_cards: 3 또는 4.
        반환: [(카드 중앙 x(기준좌표), 읽은 글자)]"""
        up = 3.0 / scale  # 1080p 기준 3배 (2배일 때 '압력솥', '차가운 냉기' 같은 받침 많은 글자를 자주 틀림)
        big = band.resize((max(1, round(band.width * up)), max(1, round(band.height * up))), Image.BICUBIC)
        words = self.ocr.read(big)
        k = 1.0 / (up * scale)  # OCR 좌표 -> 기준 좌표
        edges = CARD_LAYOUTS[n_cards]
        cards = [(edges[2 * i][0], edges[2 * i + 1][1]) for i in range(n_cards)]
        slots = [[] for _ in cards]
        tag_y = self.cfg["title_top"] + 40
        for text, x, y, w, h in words:
            x1, x2, yr, hr = x * k + left, (x + w) * k + left, y * k + self.cfg["title_top"], h * k
            if hr < 11:  # 아주 작은 글자는 무시
                continue
            if hr < 15 and yr > tag_y:  # 제목 아래 태그(피해량, 속도, 능력치 모루 ...)
                continue
            cx = (x1 + x2) / 2
            for i, (a, b) in enumerate(cards):
                if a + 20 < cx < b - 20:  # 카드 테두리 반짝임 등은 버림
                    slots[i].append((yr, x1, text))
                    break
        out = []
        for (a, b), sl in zip(cards, slots):
            if sl:
                sl.sort(key=lambda t: (round(t[0] / 14), t[1]))  # 줄 -> 왼쪽부터
                out.append(((a + b) / 2, " ".join(t[2] for t in sl)))
        return out

    def scan(self, geo):
        """증강 선택 화면이 아니면 None, 맞으면 [(카드 x(기준좌표), 읽은 글자)]."""
        img, top_ref = self._grab(geo)
        tb = self.title_band(img, geo.s, top_ref)
        if tb is None:
            self._last_title = self._last_found = None
            return None
        band, left, self.card_count = tb
        self.last_band, self.last_left = band, left
        # 카드가 그대로면(반짝이는 효과 정도만 바뀜) 이전 결과 재사용
        small = band.convert("L").resize((band.width // 4, max(1, band.height // 4)))
        if self._last_title is not None and self._last_title.size == small.size:
            diff = ImageStat.Stat(ImageChops.difference(small, self._last_title)).mean[0]
            if diff < 6 and self._reuse < 5:  # 그래도 약 2초마다 한 번은 다시 읽기
                self._reuse += 1
                return self._last_found
        self._reuse = 0
        result = self.detect_image(band, geo.s, left, self.card_count)
        self.ocr_count += 1
        self._last_title, self._last_found = small, result
        return result
