"""Tests for co-starring campaign detection."""

from __future__ import annotations

from phantomstars.campaigns import detect_campaigns
from phantomstars.config import RECENT_ANALYSIS_MODE
from phantomstars.models import EngagementEvent, SuspicionScore

BOTS = [f"bot{i}" for i in range(10)]
TARGET = "x/target"


def _scores(logins: list[str], composite: float = 0.6) -> dict[str, SuspicionScore]:
    return {
        login: SuspicionScore(
            login=login,
            account_age_score=0.9,
            profile_score=0.8,
            repo_pattern_score=0.8,
            activity_score=0.0,
            composite=composite,
            classification="suspicious",
            analysis_mode=RECENT_ANALYSIS_MODE,
            campaign_ids={},
            scan_date="2026-05-17",
            account_created_at="2026-05-10",
        )
        for login in logins
    }


def _events(logins: list[str], *repos: str) -> list[EngagementEvent]:
    return [EngagementEvent(login, repo, "star", None) for repo in repos for login in logins]


def test_group_sharing_two_repos_in_history_is_a_campaign() -> None:
    history = {login: {"x/a", "x/b"} for login in BOTS}
    result = detect_campaigns(_events(BOTS, TARGET), _scores(BOTS), history, set())
    assert set(result) == set(BOTS)
    assert len({ids[TARGET] for ids in result.values()}) == 1


def test_group_sharing_repos_only_in_current_scan_is_a_campaign() -> None:
    result = detect_campaigns(_events(BOTS, TARGET, "x/a", "x/b"), _scores(BOTS), {}, set())
    assert set(result["bot0"]) == {TARGET, "x/a", "x/b"}


def test_burst_of_blank_newcomers_is_not_a_campaign() -> None:
    newcomers = [f"new{i}" for i in range(200)]
    result = detect_campaigns(_events(newcomers, TARGET), _scores(newcomers, 0.845), {}, set())
    assert result == {}


def test_shared_popular_repos_are_not_evidence() -> None:
    history = {login: {"big/a", "big/b", "x/a"} for login in BOTS}
    events = _events(BOTS, TARGET)
    assert detect_campaigns(events, _scores(BOTS), history, {"big/a", "big/b"}) == {}
    assert detect_campaigns(events, _scores(BOTS), history, set()) != {}


def test_one_shared_repo_is_not_enough() -> None:
    history = {login: {"x/a"} for login in BOTS}
    assert detect_campaigns(_events(BOTS, TARGET), _scores(BOTS), history, set()) == {}


def test_nine_accounts_are_not_enough() -> None:
    history = {login: {"x/a", "x/b"} for login in BOTS}
    assert detect_campaigns(_events(BOTS[:9], TARGET), _scores(BOTS), history, set()) == {}


def test_clean_and_unscored_accounts_are_excluded() -> None:
    logins = [*BOTS, "legit", "unscored"]
    history = {login: {"x/a", "x/b"} for login in logins}
    scores = {**_scores(BOTS), **_scores(["legit"], 0.1)}
    assert set(detect_campaigns(_events(logins, TARGET), scores, history, set())) == set(BOTS)


def test_membership_does_not_spill_to_bystanders_or_other_repos() -> None:
    history = {login: {"x/a", "x/b"} for login in BOTS}
    events = _events([*BOTS, "newcomer"], TARGET) + _events(["bot0"], "y/other")
    result = detect_campaigns(events, _scores([*BOTS, "newcomer"]), history, set())
    assert "newcomer" not in result
    assert set(result["bot0"]) == {TARGET}


def test_campaign_id_is_independent_of_event_order_and_duplicates() -> None:
    history = {login: {"x/a", "x/b"} for login in BOTS}
    events = _events(BOTS, TARGET)
    expected = detect_campaigns(events, _scores(BOTS), history, set())
    assert detect_campaigns(events[::-1] + events, _scores(BOTS), history, set()) == expected
