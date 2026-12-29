# phantomstars | JS Labs -- https://labs.jamessawyer.co.uk/
# AI Slop Intelligence -- https://labs.jamessawyer.co.uk/ai-slop-intelligence-dashboards/
# Apache-2.0 -- https://github.com/tg12/phantomstars
"""Detect groups of accounts that repeatedly star the same repositories."""

from __future__ import annotations

import hashlib
from collections import Counter, defaultdict
from collections.abc import Mapping, Set

from phantomstars.config import MIN_CAMPAIGN_SIZE, MIN_SHARED_REPOS, SCORE_SUSPICIOUS
from phantomstars.models import EngagementEvent, SuspicionScore


def detect_campaigns(
    events: list[EngagementEvent],
    scores: dict[str, SuspicionScore],
    history: Mapping[str, Set[str]],
    popular_repos: Set[str],
) -> dict[str, dict[str, tuple[str, ...]]]:
    """Map each campaign member to its campaign ID by repository.

    history holds the repositories each account engaged with in earlier scans. Popular
    repositories are never evidence of coordination: unrelated people star them together.
    """
    members: dict[str, set[str]] = defaultdict(set)
    engaged: dict[str, set[str]] = defaultdict(set)
    for event in events:
        score = scores.get(event.user_login)
        if score and score.composite >= SCORE_SUSPICIOUS:
            members[event.repo_full_name].add(event.user_login)
            engaged[event.user_login].add(event.repo_full_name)
    evidence = {
        login: (repos | history.get(login, frozenset())) - popular_repos
        for login, repos in engaged.items()
    }

    memberships: dict[str, dict[str, tuple[str, ...]]] = defaultdict(dict)
    for repo, logins in members.items():
        counts = Counter(other for login in logins for other in evidence[login] if other != repo)
        shared = {other for other, count in counts.items() if count >= MIN_CAMPAIGN_SIZE}
        group = sorted(
            login for login in logins if len(evidence[login] & shared) >= MIN_SHARED_REPOS
        )
        if len(group) < MIN_CAMPAIGN_SIZE:
            continue
        campaign = "c-" + hashlib.sha256("|".join([repo, *group]).encode()).hexdigest()[:8]
        for login in group:
            memberships[login][repo] = (campaign,)
    return dict(memberships)
