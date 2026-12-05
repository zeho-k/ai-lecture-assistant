import re

MIN_SIMILARITY = 0.45
MIN_MARGIN = 0.04
OPENING_CUE = re.compile(
    r"^\s*(?:(?:음+|어+|자)[,\s]+)*"
    r"(?:(?:이|이번|다음|이전|앞|첫\s*번째|[가-힣]+\s+번째|제?\s*\d+\s*(?:번(?:째)?)?)\s*"
    r"(?:슬라이드|페이지)(?:에서는|에서|에는|에)\s+)?"
)


def transcript_for_matching(paragraph):
    return OPENING_CUE.sub("", paragraph).strip() or paragraph


def select_match(candidates):
    """Choose from the highest-scoring page and optional runner-up."""
    if not candidates:
        return None, None
    page, score = candidates[0]
    if score < MIN_SIMILARITY or (len(candidates) > 1 and score - candidates[1][1] < MIN_MARGIN):
        return None, score
    return page, score
