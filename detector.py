"""화면에서 증강체 선택 카드 제목을 읽어 증강체를 알아내기 (Windows 기본 OCR)."""
import asyncio

import mss
from PIL import Image, ImageChops, ImageStat
from winrt.windows.globalization import Language
from winrt.windows.graphics.imaging import BitmapAlphaMode, BitmapPixelFormat, SoftwareBitmap
from winrt.windows.media.ocr import OcrEngine
from winrt.windows.storage.streams import DataWriter

REF_W, REF_H = 1920, 1080

# 증강 카드 테두리(밝은 세로 기둥)가 있는 가로 위치 (1920x1080 기준). 3장 카드의 좌우 테두리.
CARD_EDGES = [(432, 452), (732, 751), (800, 820), (1100, 1119), (1168, 1188), (1468, 1487)]


def new_mss():
    return mss.MSS() if hasattr(mss, "MSS") else mss.mss()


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
        return loop.run_until_complete(self._recognize(img))


class AugmentDetector:
    def __init__(self, cfg):
        self.cfg = cfg
        self.ocr = OcrReader()
        self._sct = None
        self._last_title = None   # 마지막으로 OCR한 제목 영역 (작게 줄인 흑백)
        self._last_found = None   # 그때 결과 (화면이 그대로면 OCR 생략하고 재사용)
        self.ocr_count = 0
        self._reuse = 0

    def _grab(self, geo):
        """테두리 확인용 윗부분 + 제목 영역을 한 번에 캡처."""
        if self._sct is None:
            self._sct = new_mss()
        c = self.cfg
        top = min(c["frame_top"], c["title_top"])
        x1, y1 = geo.to_screen(c["title_left"], top)
        x2, y2 = geo.to_screen(c["title_right"], c["title_bottom"])
        region = {"left": int(x1), "top": int(y1), "width": int(x2 - x1), "height": int(y2 - y1)}
        shot = self._sct.grab(region)
        return Image.frombytes("RGB", shot.size, shot.rgb), top

    def frames_visible(self, img, scale, top_ref):
        """증강 선택 카드 테두리가 보이는지 (OCR보다 수백 배 가벼운 사전 확인)."""
        c = self.cfg
        g = img.convert("L")
        y0 = int((c["frame_top"] - top_ref) * scale)
        y1 = y0 + max(4, int(c["frame_height"] * scale))
        hits = 0
        for a, b in CARD_EDGES:
            xa = int((a - c["title_left"]) * scale)
            xb = int((b - c["title_left"]) * scale)
            for x in range(max(0, xa), min(g.width - 1, xb) + 1, 2):
                st = ImageStat.Stat(g.crop((x, y0, x + 1, y1)))
                if st.mean[0] > 90 and st.stddev[0] < 30:
                    hits += 1
                    break
        return hits >= c["frame_min_hits"]

    def monitors(self):
        if self._sct is None:
            self._sct = new_mss()
        return self._sct.monitors

    def detect_image(self, band, scale):
        """band: 제목 영역 이미지(PIL), scale: 화면 배율(높이/1080).
        반환: [(카드 중앙 x(기준좌표, 영역 왼쪽부터), 읽은 글자)]"""
        up = 2.0 / scale  # 1080p 기준 2배 크기로 맞추면 인식이 잘 됨
        big = band.resize((max(1, round(band.width * up)), max(1, round(band.height * up))), Image.BICUBIC)
        words = self.ocr.read(big)
        k = 1.0 / (up * scale)  # OCR 좌표 -> 기준 좌표
        items = []
        for text, x, y, w, h in words:
            if h * k < 11:  # 아주 작은 글자(등급 태그 등)는 무시
                continue
            items.append((x * k, (x + w) * k, y * k, text))
        if not items:
            return []
        items.sort(key=lambda t: t[0])
        # 가로로 많이 떨어진 단어끼리는 다른 카드
        clusters = [[items[0]]]
        right = items[0][1]
        for it in items[1:]:
            if it[0] - right > 70:
                clusters.append([it])
            else:
                clusters[-1].append(it)
            right = max(right, it[1])
        out = []
        for cl in clusters:
            cl.sort(key=lambda t: (round(t[2] / 14), t[0]))  # 줄 -> 왼쪽부터
            text = " ".join(t[3] for t in cl)
            cx = (min(t[0] for t in cl) + max(t[1] for t in cl)) / 2
            out.append((cx, text))
        return out

    def scan(self, geo):
        """증강 선택 화면이 아니면 None, 맞으면 [(카드 x(기준좌표), 읽은 글자)]."""
        img, top_ref = self._grab(geo)
        if not self.frames_visible(img, geo.s, top_ref):
            self._last_title = self._last_found = None
            return None
        c = self.cfg
        band = img.crop((0, int((c["title_top"] - top_ref) * geo.s), img.width, img.height))
        self.last_band = band
        # 카드가 그대로면(반짝이는 효과 정도만 바뀜) 이전 결과 재사용
        small = band.convert("L").resize((band.width // 4, max(1, band.height // 4)))
        if self._last_title is not None and self._last_title.size == small.size:
            diff = ImageStat.Stat(ImageChops.difference(small, self._last_title)).mean[0]
            if diff < 6 and self._reuse < 5:  # 그래도 약 2초마다 한 번은 다시 읽기
                self._reuse += 1
                return self._last_found
        self._reuse = 0
        found = self.detect_image(band, geo.s)
        self.ocr_count += 1
        result = [(cx + c["title_left"], text) for cx, text in found]
        self._last_title, self._last_found = small, result
        return result
