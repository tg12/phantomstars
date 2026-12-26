# phantomstars | JS Labs -- https://labs.jamessawyer.co.uk/
# AI Slop Intelligence -- https://labs.jamessawyer.co.uk/ai-slop-intelligence-dashboards/
# Apache-2.0 -- https://github.com/tg12/phantomstars
"""Detect coordinated engagement within individual repositories."""

from __future__ import annotations

import hashlib
from collections import Counter, defaultdict
from datetime import datetime, timedelta

from phantomstars.config import CAMPAIGN_WINDOW_HOURS, MIN_CAMPAIGN_SIZE, SCORE_SUSPICIOUS
from phantomstars.models import EngagementEvent, SuspicionScore


def detect_campaigns(
    events: list[EngagementEvent],
    scores: dict[str, SuspicionScore],
) -> dict[str, dict[str, tuple[str, ...]]]:
    """Map each login to its campaign IDs by repository."""
    by_repo: dict[str, list[tuple[datetime, str]]] = defaultdict(list)
    for event in events:
        score = scores.get(event.user_login)
        if score and score.composite >= SCORE_SUSPICIOUS and event.occurred_at is not None:
            by_repo[event.repo_full_name].append((event.occurred_at, event.user_login))

    memberships: dict[str, dict[str, tuple[str, ...]]] = defaultdict(dict)
    window = timedelta(hours=CAMPAIGN_WINDOW_HOURS)
    for repo, timeline in by_repo.items():
        timeline.sort()
        counts: Counter[str] = Counter()
        start = 0
        groups: set[frozenset[str]] = set()
        for end, (timestamp, login) in enumerate(timeline):
            counts[login] += 1
            while timestamp - timeline[start][0] > window:
                outgoing = timeline[start][1]
                counts[outgoing] -= 1
                if counts[outgoing] == 0:
                    del counts[outgoing]
                start += 1
            # Only record a window when the next event would exceed its span.
            if end + 1 < len(timeline) and timeline[end + 1][0] - timeline[start][0] <= window:
                continue
            if len(counts) >= MIN_CAMPAIGN_SIZE:
                groups.add(frozenset(counts))
                # Consume these events so the next window cannot recount this burst.
                start = end + 1
                counts.clear()

        ids: dict[str, list[str]] = defaultdict(list)
        for members in groups:
            key = "|".join([repo, *sorted(members)])
            campaign = "c-" + hashlib.sha256(key.encode()).hexdigest()[:8]
            for login in members:
                ids[login].append(campaign)
        for login, campaigns in ids.items():
            memberships[login][repo] = tuple(sorted(campaigns))
    return dict(memberships)
