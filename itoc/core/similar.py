"""Which reports are about the same thing? Word overlap, no language model.

Cosine over stemmed words. Product names (vpn, git) and repeated words weigh
more; words found in any report (접속, 오류, 실패) weigh little. Measured on
sample reports: the same outage mostly scores 0.48 or more, while 'the wiki
fails though VPN works' scores 0.40 against a VPN outage.
"""
from __future__ import annotations

import math
from collections import Counter

from .triage import tokens

SAME = 0.45      # two reports describe the same problem
COVERED = 0.40   # a guide already speaks about this problem
GENERIC = {"접속", "연결", "실패", "오류", "요청", "문제", "아침", "사내", "입력", "다시", "사용", "확인", "화면", "불가",
           "업데이트", "전체"}


def vector(text: str) -> dict[str, float]:
    v = {t: (0.3 if t in GENERIC else 1.0) * (1 + math.log(n)) for t, n in Counter(tokens(text)).items()}
    size = math.sqrt(sum(x * x for x in v.values())) or 1.0
    return {t: x / size for t, x in v.items()}


def score(a: dict, b: dict) -> float:
    if len(a) > len(b):
        a, b = b, a
    return sum(x * b[t] for t, x in a.items() if t in b)


def groups(items: list[dict], at_least: int) -> list[list[dict]]:
    """Groups around one central report, biggest first; the centre comes first.

    Every member resembles the centre itself, so a chain of half-similar
    reports does not pile up. The category is not compared: the classifier may
    scatter an outage it has never seen over several categories."""
    vec = [vector(x["text"]) for x in items]
    near = [{i} for i in range(len(items))]
    for i in range(len(items)):
        for j in range(i):
            if score(vec[i], vec[j]) >= SAME:
                near[i].add(j)
                near[j].add(i)
    left, out = set(range(len(items))), []
    while left:
        c = max(sorted(left), key=lambda i: len(near[i] & left))
        g = near[c] & left
        if len(g) < at_least:
            break
        out.append([items[c], *(items[i] for i in sorted(g - {c}))])
        left -= g
    return out


def common(values):
    return Counter(values).most_common(1)[0][0]
