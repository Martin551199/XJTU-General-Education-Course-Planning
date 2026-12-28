"""Rating labels shared by the two public review importers."""

import re
import unicodedata

RATING_VALUES = {"强推": 5, "推荐": 4, "一般": 3, "避雷": 2, "强避雷": 1}


def parse_rating(raw: str) -> str:
    label = unicodedata.normalize("NFKC", raw).strip()
    match = re.fullmatch(
        r"(强推|推荐|一般|强避雷|避雷)(?:\s*\(\s*([1-5])\s*(?:分|/\s*5)?\s*\))?", label
    )
    if not match:
        return ""
    rating, score = match.groups()
    return rating if not score or int(score) == RATING_VALUES[rating] else ""
