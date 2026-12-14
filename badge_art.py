"""티어 배지 그림 (PIL로 4배 크게 그린 뒤 줄여서 가장자리를 부드럽게).

롤 UI 느낌: 금테 두른 육각 엠블럼 + 티어 색 그라데이션 + 윗부분 광택 + 그림자 글자.
"""
from PIL import Image, ImageChops, ImageDraw, ImageFont

SS = 4  # 슈퍼샘플링 배율
BASE_W, BASE_H = 58, 66  # 1080p, 크기 배율 1 기준

_FONT_CACHE = {}


def _font(px):
    if px not in _FONT_CACHE:
        for name in ("malgunbd.ttf", "arialbd.ttf"):
            try:
                _FONT_CACHE[px] = ImageFont.truetype(name, px)
                break
            except Exception:
                continue
        else:
            _FONT_CACHE[px] = ImageFont.load_default()
    return _FONT_CACHE[px]


def _rgb(hex_color):
    h = hex_color.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _mix(c1, c2, t):
    return tuple(round(a + (b - a) * t) for a, b in zip(c1, c2))


def _hexagon(w, h, inset):
    """위아래가 뾰족한 육각형 꼭짓점 (inset만큼 안쪽으로)."""
    cx = w / 2
    k = 0.25  # 어깨 높이 비율
    top, bot = inset * 1.15, h - inset * 1.15
    left, right = inset, w - inset
    hh = bot - top
    return [(cx, top), (right, top + hh * k), (right, top + hh * (1 - k)),
            (cx, bot), (left, top + hh * (1 - k)), (left, top + hh * k)]


def _vgrad(size, stops):
    """세로 그라데이션. stops: [(위치 0~1, (r,g,b))]"""
    w, h = size
    col = Image.new("RGB", (1, h))
    px = col.load()
    for y in range(h):
        t = y / max(1, h - 1)
        for (p0, c0), (p1, c1) in zip(stops, stops[1:]):
            if p0 <= t <= p1:
                px[0, y] = _mix(c0, c1, (t - p0) / max(1e-6, p1 - p0))
                break
    return col.resize((w, h))


def _layer(canvas, fill_img, mask_pts):
    w, h = canvas.size
    m = Image.new("L", (w, h), 0)
    ImageDraw.Draw(m).polygon(mask_pts, fill=255)
    canvas.paste(fill_img, (0, 0), m)
    return m


# 티어별 금테 색 (S는 밝은 금, 낮은 티어일수록 칙칙하게)
_FRAME = {
    "S": [(0, (255, 244, 200)), (0.45, (232, 196, 105)), (1, (140, 100, 35))],
    "A": [(0, (240, 230, 210)), (0.45, (200, 170, 110)), (1, (120, 90, 40))],
    "B": [(0, (225, 228, 232)), (0.5, (160, 166, 175)), (1, (85, 90, 100))],
    "C": [(0, (210, 180, 150)), (0.5, (150, 115, 80)), (1, (80, 60, 40))],
}
_FRAME_DULL = [(0, (130, 130, 140)), (0.5, (85, 85, 95)), (1, (45, 45, 55))]


def render_badge(letter, color, scale=1.0):
    """RGBA 배지 이미지 (진짜 알파). letter: S/A/B/.../?/-, color: 티어 색 '#rrggbb'"""
    W, H = max(8, round(BASE_W * scale)), max(8, round(BASE_H * scale))
    w, h = W * SS, H * SS
    u = w / BASE_W  # 기준 1px의 크기
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    base = _rgb(color)

    # 1) 바깥 어두운 테두리
    outer = Image.new("L", (w, h), 0)
    ImageDraw.Draw(outer).polygon(_hexagon(w, h, 0.5 * u), fill=255)
    img.paste((10, 12, 16, 255), (0, 0), outer)
    # 2) 금테
    frame = _vgrad((w, h), _FRAME.get(letter, _FRAME_DULL))
    _layer(img, frame, _hexagon(w, h, 2.2 * u))
    # 3) 금테 안쪽 어두운 홈
    _layer(img, Image.new("RGB", (w, h), (14, 18, 24)), _hexagon(w, h, 5.2 * u))
    # 4) 티어 색 그라데이션 (위는 밝게, 아래는 어둡게)
    fill = _vgrad((w, h), [(0, _mix(base, (255, 255, 255), 0.35)), (0.5, base),
                           (1, _mix(base, (0, 0, 0), 0.55))])
    inner = _layer(img, fill, _hexagon(w, h, 6.6 * u))
    # 5) 윗부분 광택 (안쪽 위 절반에 흰빛 살짝)
    gloss = Image.new("L", (w, h), 0)
    gd = ImageDraw.Draw(gloss)
    gd.ellipse([-w * 0.35, -h * 0.62, w * 1.35, h * 0.47], fill=70)
    gloss = ImageChops.multiply(gloss, inner)
    white = Image.new("RGBA", (w, h), (255, 255, 255, 0))
    white.putalpha(gloss)
    img = Image.alpha_composite(img, white)
    # 6) 안쪽 아래 그림자선 (입체감)
    d = ImageDraw.Draw(img)
    hx = _hexagon(w, h, 6.6 * u)
    d.line([hx[4], hx[3], hx[2]], fill=(0, 0, 0, 90), width=max(1, round(1.6 * u)))
    # 7) S 티어는 작은 반짝임
    if letter == "S":
        for (sx, sy, r) in ((0.27, 0.30, 2.6), (0.75, 0.70, 2.0)):
            x, y, rr = sx * w, sy * h, r * u
            d.polygon([(x, y - rr * 1.8), (x + rr * 0.45, y), (x, y + rr * 1.8), (x - rr * 0.45, y)],
                      fill=(255, 255, 240, 220))
            d.polygon([(x - rr * 1.8, y), (x, y - rr * 0.45), (x + rr * 1.8, y), (x, y + rr * 0.45)],
                      fill=(255, 255, 240, 220))
    # 8) 글자 (그림자 + 어두운 외곽선 + 흰 글자)
    font = _font(round((30 if len(letter) == 1 else 24) * u))
    cx, cy = w / 2, h * 0.5
    sw = max(1, round(1.8 * u))
    d.text((cx + 1.2 * u, cy + 1.8 * u), letter, font=font, anchor="mm", fill=(0, 0, 0, 150),
           stroke_width=sw, stroke_fill=(0, 0, 0, 150))
    d.text((cx, cy), letter, font=font, anchor="mm", fill=(255, 255, 255, 255),
           stroke_width=sw, stroke_fill=(20, 22, 28, 255))
    return img.resize((W, H), Image.LANCZOS)


def render_label(text, scale=1.0):
    """배지 아래 작은 글씨 (점수/이름) - 금테 두른 어두운 알약 모양."""
    font = _font(round(11 * scale * SS))
    tmp = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    x0, y0, x1, y1 = tmp.textbbox((0, 0), text, font=font, anchor="lt")
    padx, pady = 8 * scale * SS, 3 * scale * SS
    w, h = round(x1 - x0 + padx * 2), round(y1 - y0 + pady * 2 + 2 * SS)
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    r = h / 2
    d.rounded_rectangle([0, 0, w - 1, h - 1], radius=r, fill=(10, 12, 16, 255))
    d.rounded_rectangle([SS, SS, w - 1 - SS, h - 1 - SS], radius=r - SS, fill=(20, 24, 32, 255),
                        outline=(160, 130, 70, 255), width=max(1, round(1.2 * scale * SS)))
    d.text((w / 2, h / 2), text, font=font, anchor="mm", fill=(240, 230, 210, 255))
    return img.resize((max(1, round(w / SS)), max(1, round(h / SS))), Image.LANCZOS)


def keyed(img, key_rgb, edge_rgb=(10, 12, 16)):
    """tkinter 투명색(색 키) 창에 올릴 수 있게: 반투명 가장자리는 어두운 색과 섞고, 거의 투명한 곳은 투명색으로."""
    r, g, b, a = img.split()
    rgb = Image.merge("RGB", (r, g, b))
    edge = Image.new("RGB", img.size, edge_rgb)
    out = Image.composite(rgb, edge, a)
    mask = a.point(lambda v: 255 if v < 80 else 0)
    out.paste(key_rgb, (0, 0), mask)
    return out
