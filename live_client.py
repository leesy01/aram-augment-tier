"""라이엇 공식 Live Client Data API(게임 중에만 열림)로 내 챔피언/상태 알아내기."""
import requests
import urllib3

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

BASE = "https://127.0.0.1:2999/liveclientdata"
PREFIX = "game_character_displayname_"
_session = requests.Session()
_session.verify = False


def _get(path):
    r = _session.get(BASE + path, timeout=1.5)
    r.raise_for_status()
    return r.json()


_me_name = None  # 내 라이엇 ID (한 게임 동안 그대로라 한 번만 물어봄)


def get_me(need_time=True):
    """게임 중이면 {"champ": 'Ahri', "dead": bool, "items": [아이템ID..], "game_time": 초}, 아니면 None.
    need_time=False면 게임 시간 요청을 생략 (요청 수 줄이기)."""
    global _me_name
    try:
        players = _get("/playerlist")
        if _me_name is None:
            _me_name = str(_get("/activeplayername")).lower()
    except Exception:
        _me_name = None
        return None
    for p in players:
        ids = {str(p.get("riotId", "")).lower(), str(p.get("summonerName", "")).lower()}
        if _me_name in ids:
            raw = p.get("rawChampionName", "")
            champ = raw[len(PREFIX):] if raw.startswith(PREFIX) else raw
            if not champ:
                return None
            game_time = None
            if need_time:
                try:
                    game_time = float(_get("/gamestats").get("gameTime", 0))
                except Exception:
                    game_time = 0.0
            return {
                "champ": champ,
                "dead": bool(p.get("isDead")),
                "items": [int(i.get("itemID", 0)) for i in p.get("items", [])],
                "game_time": game_time,
            }
    _me_name = None  # 목록에 내가 없으면 다음엔 다시 물어봄 (게임이 바뀐 경우)
    return None


def get_my_champion():
    me = get_me()
    return me["champ"] if me else None
