"""설정 파일(config.json) 읽기/쓰기. 좌표는 모두 1920x1080 기준이며 실제 화면 크기에 맞게 자동 변환됩니다."""
import json
import os
import sys

# exe로 실행하면 exe가 있는 폴더, 파이썬으로 실행하면 이 파일이 있는 폴더에 설정/데이터 저장
if getattr(sys, "frozen", False):
    APP_DIR = os.path.dirname(sys.executable)
else:
    APP_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(APP_DIR, "config.json")

CONFIG_VERSION = 3

DEFAULTS = {
    "config_version": CONFIG_VERSION,

    # 게임 화면 영역
    "monitor": 1,                 # 게임이 켜진 모니터 번호 (1 = 주 모니터)
    "auto_resolution": True,      # True: 모니터 전체를 게임 화면으로 사용
    "game_x": 0,                  # auto_resolution이 False일 때 게임 화면 위치/크기
    "game_y": 0,
    "game_width": 1920,
    "game_height": 1080,

    # 증강체 제목 읽는 영역 (1920x1080 기준, 실제 게임 화면으로 맞춤)
    "title_top": 418,
    "title_bottom": 485,
    "title_left": 400,
    "title_right": 1520,

    # 증강 선택 화면인지 확인 (카드 테두리 위치, 1080 기준)
    "frame_top": 385,
    "frame_height": 40,
    "frame_min_hits": 5,          # 카드 테두리 6개(3장 기준) 중 몇 개 보여야 증강 화면으로 볼지. 4장일 땐 8개 중 이 값+2

    # 티어 배지 표시 (1920x1080 기준)
    "badge_y": 700,               # 배지 세로 위치 (카드 아래쪽 테두리 근처)
    "badge_size": 1.0,            # 배지 크기 배율
    "show_score": False,          # op.gg 성능 점수도 함께 표시
    "show_name": False,           # 인식한 증강체 이름도 함께 표시 (인식 확인용)

    # 켜짐 표시 (게임 중 화면 구석에 작게)
    "show_status": True,
    "status_x": 12,               # 게임 화면 왼쪽 위에서부터 거리 (1080 기준)
    "status_y": 12,

    # 추천 아이템 패널
    "show_build": True,           # 추천 아이템 기능 사용
    "build_auto": True,           # 게임 시작 직후 / 죽어 있을 때 자동 표시
    "build_early_seconds": 90,    # 게임 시작 후 몇 초까지 자동 표시
    "build_hotkey": "F9",         # 패널 켜기/끄기 단축키 (예: F9, Ctrl+B, Alt+Shift+I)
    "build_rows": 2,              # 핵심 빌드를 몇 개까지 보여줄지
    "build_x": 12,                # 패널 위치 (게임 화면 왼쪽 위에서부터, 1080 기준)
    "build_y": 52,
    "build_size": 1.0,            # 패널 크기 배율

    # 게임 기록 (인식 확인용): 증강 화면이 뜰 때마다 debug/game_*/ 에 화면 저장
    "record_games": not getattr(sys, "frozen", False),   # exe(배포용)는 기본 끔 — 사진이 계속 쌓이지 않게
    "capture_hotkey": "F10",      # 누르면 지금 화면 저장 (증강 화면인데 티어가 안 뜰 때)

    # 동작
    "scan_interval_ms": 350,      # 화면 읽는 간격
    "match_threshold": 0.6,       # 이름 일치 기준 (낮출수록 관대)
    "cache_hours": 6,             # op.gg 데이터 새로 받는 주기
    "refresh_every_game": True,   # 게임 시작할 때마다 op.gg에서 최신 티어 받기
}


# 버전이 올라갈 때 예전 기본값을 새 기본값으로 바꿔줄 항목 {항목: 예전 기본값}
_MIGRATIONS = {
    2: {"title_top": 385, "title_bottom": 452},  # 제목 영역이 실제 화면보다 위에 있어 글자가 잘렸음
    3: {"title_bottom": 478, "frame_min_hits": 4},  # 두 줄 제목 여유 / 오인식 줄이기
}


def load():
    cfg = dict(DEFAULTS)
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, encoding="utf-8") as f:
                user = json.load(f)
            ver = user.get("config_version", 1)
            for v, olds in _MIGRATIONS.items():
                if ver < v:
                    for k, old in olds.items():
                        if user.get(k) == old:  # 직접 바꾼 값은 그대로 둠
                            user.pop(k)
            user["config_version"] = CONFIG_VERSION
            cfg.update(user)
            if ver < CONFIG_VERSION:
                save(cfg)
        except Exception as e:
            print(f"[설정] config.json 읽기 실패, 기본값 사용: {e}")
    else:
        save(cfg)
    return cfg


def save(cfg):
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
