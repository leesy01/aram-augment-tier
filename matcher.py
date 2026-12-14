"""OCR로 읽은 글자를 실제 증강체 이름과 맞추기 (한글 자모 단위 유사도)."""
import re
from difflib import SequenceMatcher

_CHO = "ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ"
_JUNG = "ㅏㅐㅑㅒㅓㅔㅕㅖㅗㅘㅙㅚㅛㅜㅝㅞㅟㅠㅡㅢㅣ"
_JONG = " ㄱㄲㄳㄴㄵㄶㄷㄹㄺㄻㄼㄽㄾㄿㅀㅁㅂㅄㅅㅆㅇㅈㅊㅋㅌㅍㅎ"


def normalize(s):
    return re.sub(r"[^0-9A-Za-z가-힣]", "", s).lower()


def to_jamo(s):
    out = []
    for ch in s:
        code = ord(ch) - 0xAC00
        if 0 <= code < 11172:
            out.append(_CHO[code // 588])
            out.append(_JUNG[(code % 588) // 28])
            if code % 28:
                out.append(_JONG[code % 28])
        else:
            out.append(ch)
    return "".join(out)


class AugmentMatcher:
    def __init__(self, names):
        self.entries = []
        for n in names:
            j = to_jamo(normalize(n))
            if j:
                self.entries.append((n, j))

    def match(self, text, threshold=0.6):
        """가장 비슷한 증강체 이름과 점수(0~1). 기준 미달이면 (None, score)."""
        norm = normalize(text)
        q = to_jamo(norm)
        if len(q) < 3:
            return None, 0.0
        scored = []
        for name, j in self.entries:
            score = SequenceMatcher(None, q, j, autojunk=False).ratio()
            # 제목이 잘려서 앞부분만 읽혔을 때를 대비 (약간 감점). 한 글자만 읽힌 건 너무 애매해서 제외
            if len(q) < len(j) and len(norm) >= 2:
                pre = SequenceMatcher(None, q, j[:len(q)], autojunk=False).ratio() * 0.9
                score = max(score, pre)
            scored.append((score, name))
        if not scored:
            return None, 0.0
        scored.sort(reverse=True)
        best_score, best = scored[0]
        second = scored[1][0] if len(scored) > 1 else 0.0
        # 점수가 충분히 높거나, 조금 낮아도 2등과 차이가 크면 인정
        self.last_candidate = best  # 실패했을 때 기록용
        if best_score >= threshold or (best_score >= threshold - 0.1 and best_score - second >= 0.15):
            return best, best_score
        return None, best_score
