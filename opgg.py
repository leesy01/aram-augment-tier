"""op.gg 무작위 총력전: 아수라장 증강체 티어 데이터 가져오기 (캐시 포함)."""
import html as htmlmod
import json
import os
import re
import time

import requests

BASE_URL = "https://op.gg/ko/lol/modes/aram-mayhem"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/130.0 Safari/537.36",
    "Accept-Language": "ko-KR,ko;q=0.9",
}

# op.gg 내부 tier 값 -> 화면에 보이는 등급 (op.gg 배지와 같은 색)
TIER_LABELS = {0: "S", 1: "A", 2: "B", 3: "C", 4: "D", 5: "E"}
TIER_COLORS = {0: "#00BBA3", 1: "#EB9C00", 2: "#9AA4AF", 3: "#907659", 4: "#676678", 5: "#424254"}
RARITY_NAMES = {1: "실버", 4: "골드", 8: "프리즘"}

_AUG_RE = re.compile(
    r'\{\\"id\\":(\d+),\\"tier\\":(\d+),\\"performance\\":([\d.]+),\\"popular\\":([\d.]+),'
    r'\\"name\\":\\"((?:[^"\\]|\\\\.)*?)\\",\\"key\\":\\"([^"\\]*)\\".*?\\"rarity\\":(\d+)'
)
_CHAMP_RE = re.compile(
    r'\{\\"key\\":\\"([a-z0-9]+)\\",\\"name\\":\\"([^"\\]+)\\",\\"image_url\\":\\"[^"\\]*/champion/([A-Za-z0-9]+)\.png\\"'
)


def _unescape(s):
    try:
        return json.loads('"' + s.replace('\\\\', '\\') + '"')
    except Exception:
        return s


class OpggData:
    def __init__(self, cache_dir, max_age_hours=6):
        self.cache_dir = cache_dir
        self.max_age = max_age_hours * 3600
        os.makedirs(cache_dir, exist_ok=True)
        self._mem = {}
        self.champions = self._load_json("champions.json") or {}

    # ---------- 캐시 ----------
    def _path(self, name):
        return os.path.join(self.cache_dir, name)

    def _load_json(self, name, max_age=None):
        p = self._path(name)
        if not os.path.exists(p):
            return None
        if max_age is not None and time.time() - os.path.getmtime(p) > max_age:
            return None
        try:
            with open(p, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return None

    def _save_json(self, name, data):
        with open(self._path(name), "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)

    # ---------- 파싱 ----------
    @staticmethod
    def parse_augments(html):
        result = {}
        for aid, tier, perf, pop, name, key, rarity in _AUG_RE.findall(html):
            name = _unescape(name)
            result[name] = {
                "id": int(aid), "tier": int(tier), "performance": float(perf),
                "popular": float(pop), "key": key, "rarity": int(rarity),
            }
        return result

    @staticmethod
    def parse_champions(html):
        champs = {}
        for key, name, internal in _CHAMP_RE.findall(html):
            champs[internal.lower()] = {"key": key, "name": _unescape(name), "internal": internal}
        return champs

    def _fetch(self, url):
        r = requests.get(url, headers=HEADERS, timeout=15)
        r.raise_for_status()
        return r.text

    # ---------- 공개 API ----------
    def champion_key(self, internal_name):
        """라이엇 내부 이름(예: MonkeyKing, MasterYi) -> op.gg 키."""
        info = self.champions.get(internal_name.lower())
        return info["key"] if info else internal_name.lower()

    def champion_display_name(self, internal_name):
        info = self.champions.get(internal_name.lower())
        return info["name"] if info else internal_name

    def get_augments(self, opgg_key, force=False):
        """챔피언의 증강체 티어 dict {이름: info}. 캐시가 오래되면 새로 받음."""
        cache_name = f"augments_{opgg_key}.json"
        if not force:
            if opgg_key in self._mem:
                return self._mem[opgg_key]
            cached = self._load_json(cache_name, self.max_age)
            if cached:
                self._mem[opgg_key] = cached
                return cached
        try:
            html = self._fetch(f"{BASE_URL}/{opgg_key}/augments")
            data = self.parse_augments(html)
            champs = self.parse_champions(html)
            if champs:
                self.champions.update(champs)
                self._save_json("champions.json", self.champions)
            if data:
                self._save_json(cache_name, data)
                self._mem[opgg_key] = data
                return data
        except Exception as e:
            print(f"[op.gg] {opgg_key} 데이터 가져오기 실패: {e}")
        # 실패하면 오래된 캐시라도 사용
        stale = self._load_json(cache_name)
        if stale:
            self._mem[opgg_key] = stale
        return stale or {}

    def get_cached(self, opgg_key):
        """저장된 데이터를 기간과 상관없이 바로 반환 (없으면 None)."""
        return self._mem.get(opgg_key) or self._load_json(f"augments_{opgg_key}.json")

    # ---------- 아이템 빌드 ----------
    @staticmethod
    def parse_build(html):
        """빌드 페이지의 표에서 시작 아이템/신발/핵심 빌드 추출 (가벼운 정규식 파싱).
        반환: {"start": [[{id,name}..], ..], "boots": [...], "core": [...]} (op.gg 순서 = 추천 순서)"""
        sections = {"시작 아이템": "start", "신발": "boots", "핵심 빌드": "core"}
        out = {"start": [], "boots": [], "core": []}
        for table in re.findall(r"<table[^>]*>(.*?)</table>", html, re.S):
            th = re.search(r"<thead>.*?<th[^>]*>(.*?)</th>", table, re.S)
            key = sections.get(re.sub(r"<[^>]+>", "", th.group(1)).strip()) if th else None
            if not key:
                continue
            body = re.search(r"<tbody[^>]*>(.*)</tbody>", table, re.S)
            for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", body.group(1) if body else "", re.S):
                items = []
                for img in re.findall(r"<img [^>]*>", tr):
                    m = re.search(r'src="[^"]*/item/(\d+)\.png', img)
                    if m:
                        alt = re.search(r'alt="([^"]*)"', img)
                        items.append({"id": int(m.group(1)), "name": htmlmod.unescape(alt.group(1)) if alt else ""})
                if items:
                    out[key].append(items)
        return out

    def get_build(self, opgg_key, force=False):
        cache_name = f"build_{opgg_key}.json"
        if not force:
            cached = self._load_json(cache_name, self.max_age)
            if cached:
                return cached
        try:
            data = self.parse_build(self._fetch(f"{BASE_URL}/{opgg_key}/build"))
            if data["core"] or data["start"]:
                self._save_json(cache_name, data)
                return data
        except Exception as e:
            print(f"[op.gg] {opgg_key} 빌드 가져오기 실패: {e}")
        return self._load_json(cache_name)

    def get_cached_build(self, opgg_key):
        return self._load_json(f"build_{opgg_key}.json")

    def item_icon(self, item_id):
        """아이템 아이콘 파일 경로 (없으면 내려받음). 실패하면 None."""
        d = os.path.join(self.cache_dir, "items")
        os.makedirs(d, exist_ok=True)
        p = os.path.join(d, f"{item_id}.png")
        if os.path.exists(p):
            return p
        try:
            r = requests.get(f"https://opgg-static.akamaized.net/meta/images/lol/latest/item/{item_id}.png"
                             "?image=q_auto:good,f_png,w_64,h_64", headers=HEADERS, timeout=10)
            r.raise_for_status()
            with open(p, "wb") as f:
                f.write(r.content)
            return p
        except Exception as e:
            print(f"[op.gg] 아이템 아이콘 {item_id} 받기 실패: {e}")
            return None

    def clear_memory(self):
        self._mem.clear()
