"""Tests for targeted scan behavior."""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest
import requests

from phantomstars.config import LIFETIME_ANALYSIS_MODE, RECENT_ANALYSIS_MODE
from phantomstars.main import (
    _build_repo_reports,
    _classify_repo,
    _collect_repo_events,
    _filter_allowlisted_events,
    _load_engagement_history,
    _load_prior_likely_fake_history,
    _load_trending_repos,
    _parse_analysis_mode,
    _parse_target_repo,
    _read_github_token,
    _scan_client,
)
from phantomstars.models import EngagementEvent, EngagementSample, SuspicionScore

SCAN_DATE = "2026-05-18"


def _score(
    login: str,
    repo: str,
    *,
    classification: str = "likely_fake",
    campaign_id: str | None = None,
) -> SuspicionScore:
    return SuspicionScore(
        login=login,
        account_age_score=0.9,
        profile_score=0.8,
        repo_pattern_score=0.8,
        activity_score=0.7,
        composite=0.8,
        classification=classification,  # type: ignore[arg-type]
        analysis_mode=RECENT_ANALYSIS_MODE,
        campaign_ids={repo: (campaign_id,)} if campaign_id else {},
        scan_date=SCAN_DATE,
        account_created_at="2026-05-10",
        target_repos=(repo,),
    )


def _event(login: str, repo: str) -> EngagementEvent:
    return EngagementEvent(
        user_login=login,
        repo_full_name=repo,
        kind="star",
        occurred_at=None,
    )


class RetryClient:
    def __init__(self, responses: list[list[EngagementEvent]]) -> None:
        self.responses = responses
        self.calls = 0
        self.lifetime_calls = 0

    def get_recent_engagement(self, repo_full_name: str) -> EngagementSample:
        response = self.responses[self.calls]
        self.calls += 1
        return EngagementSample(response, True)

    def get_lifetime_engagement(self, repo_full_name: str) -> list[EngagementEvent]:
        self.lifetime_calls += 1
        return self.responses[0]


def test_build_repo_reports_includes_clean_target_when_explicitly_scanned() -> None:
    reports = _build_repo_reports(
        visible_scores=[],
        visible_events=[_event("real-user", "owner/repo")],
        scan_date=SCAN_DATE,
        analysis_mode=RECENT_ANALYSIS_MODE,
        scanned_repos={"owner/repo"},
        repo_discovery_sources={"owner/repo": {"github_trending"}},
        repo_sample_completeness={"owner/repo": True},
    )

    assert len(reports) == 1
    assert reports[0].full_name == "owner/repo"
    assert reports[0].classification == "clean"
    assert reports[0].analysis_mode == RECENT_ANALYSIS_MODE
    assert reports[0].fakeness_ratio == 0.0
    assert reports[0].known_likely_fake == 0
    assert reports[0].repeat_offenders == 0
    assert reports[0].allowlisted_excluded == 0
    assert reports[0].discovery_sources == ("github_trending",)
    assert reports[0].event_sample_complete is True


def test_build_repo_reports_uses_flagged_accounts_for_ratios() -> None:
    reports = _build_repo_reports(
        visible_scores=[
            _score("bot-1", "owner/repo", campaign_id="c-1"),
            _score("user-2", "owner/repo", classification="suspicious"),
        ],
        visible_events=[
            _event("bot-1", "owner/repo"),
            _event("user-2", "owner/repo"),
            _event("user-3", "owner/repo"),
        ],
        scan_date=SCAN_DATE,
        analysis_mode=RECENT_ANALYSIS_MODE,
        scanned_repos={"owner/repo"},
        historical_likely_fake_dates={
            "bot-1": {"2026-05-16", "2026-05-17"},
            "user-3": {"2026-05-17"},
        },
        repo_discovery_sources={"owner/repo": {"github_search_recent", "reddit_osinttools"}},
        repo_sample_completeness={"owner/repo": False},
        allowlisted_by_repo={"owner/repo": {"allowlisted-user"}},
    )

    assert len(reports) == 1
    assert reports[0].likely_fake == 1
    assert reports[0].suspicious == 1
    assert reports[0].campaign_count == 1
    assert reports[0].fakeness_ratio == 0.333
    assert reports[0].known_likely_fake == 2
    assert reports[0].known_likely_fake_ratio == 0.667
    assert reports[0].repeat_offenders == 1
    assert reports[0].allowlisted_excluded == 1
    assert reports[0].discovery_sources == ("github_search_recent", "reddit_osinttools")
    assert reports[0].event_sample_complete is False


def test_filter_allowlisted_events_removes_users_from_repo_metrics() -> None:
    filtered, excluded = _filter_allowlisted_events(
        [
            _event("allowlisted-user", "owner/repo"),
            _event("visible-user", "owner/repo"),
            _event("allowlisted-user", "owner/repo"),
        ],
        {"allowlisted-user"},
    )

    assert [event.user_login for event in filtered] == ["visible-user"]
    assert excluded == {"owner/repo": {"allowlisted-user"}}


def test_load_prior_likely_fake_history_filters_non_likely_fake(tmp_path: Path) -> None:
    ledger = tmp_path / "suspects.jsonl"
    ledger.write_text(
        "\n".join(
            [
                '{"login":"bot-1","classification":"likely_fake","detection_rule":"co_starring","scan_date":"2026-05-16"}',
                '{"login":"bot-1","classification":"likely_fake","detection_rule":"co_starring","scan_date":"2026-05-17"}',
                '{"login":"old-rule","classification":"likely_fake","scan_date":"2026-05-16"}',
                '{"login":"user-2","classification":"suspicious","scan_date":"2026-05-17"}',
                '{"login":"bot-3","classification":"likely_fake","detection_rule":"co_starring","scan_date":"2026-05-18"}',
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    history = _load_prior_likely_fake_history(ledger)

    assert history == {
        "bot-1": {"2026-05-16", "2026-05-17"},
        "bot-3": {"2026-05-18"},
    }


def test_parse_target_repo_reads_owner_repo(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PHANTOMSTARS_TARGET_REPO", "owner/repo")
    assert _parse_target_repo() == "owner/repo"


@pytest.mark.parametrize(
    "value", ["not-a-repo", "owner/..", "owner/repo?query", "owner/repo/extra"]
)
def test_parse_target_repo_rejects_invalid_value(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv("PHANTOMSTARS_TARGET_REPO", value)
    with pytest.raises(ValueError, match="owner/repo"):
        _parse_target_repo()


def test_parse_target_repo_returns_none_when_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PHANTOMSTARS_TARGET_REPO", raising=False)
    assert _parse_target_repo() is None


def test_collect_repo_events_retries_once_in_targeted_mode() -> None:
    client = RetryClient([[], [_event("user-1", "owner/repo")]])

    events = _collect_repo_events(
        client,
        "owner/repo",
        targeted_mode=True,
        analysis_mode=RECENT_ANALYSIS_MODE,
    )

    assert len(events.events) == 1
    assert events.complete
    assert client.calls == 2


def test_collect_repo_events_uses_lifetime_path_when_requested() -> None:
    client = RetryClient([[_event("user-1", "owner/repo")]])

    events = _collect_repo_events(
        client,
        "owner/repo",
        targeted_mode=True,
        analysis_mode=LIFETIME_ANALYSIS_MODE,
    )

    assert len(events.events) == 1
    assert events.complete
    assert client.lifetime_calls == 1
    assert client.calls == 0


def test_parse_analysis_mode_defaults_to_recent(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PHANTOMSTARS_REQUEST_DEPTH", raising=False)
    assert _parse_analysis_mode() == RECENT_ANALYSIS_MODE


def test_parse_analysis_mode_reads_lifetime_request(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PHANTOMSTARS_REQUEST_DEPTH", "lifetime-request")
    assert _parse_analysis_mode() == LIFETIME_ANALYSIS_MODE


def test_read_github_token_reads_trimmed_value(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GH_TOKEN", "  token-value  ")
    assert _read_github_token() == "token-value"


def test_read_github_token_requires_value(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GH_TOKEN", raising=False)
    with pytest.raises(RuntimeError, match="GH_TOKEN is required"):
        _read_github_token()


@pytest.mark.parametrize("status", [401, 403, 200])
def test_fallback_only_on_rejected_pat(monkeypatch, status: int) -> None:
    monkeypatch.setenv("GH_TOKEN", "pat")
    monkeypatch.setenv("PHANTOMSTARS_ACTIONS_TOKEN", "actions")
    responses = iter([status, 200])

    def get(*args, **kwargs):
        response = requests.Response()
        response.status_code = next(responses)
        response._content = b"{}"
        return response

    monkeypatch.setattr(requests.Session, "get", get)
    if status == 403:
        with pytest.raises(requests.HTTPError):
            _scan_client()
    else:
        _, can_notify = _scan_client()
        assert can_notify == (status == 200)


def test_shared_account_does_not_transfer_campaign_to_other_repo() -> None:
    score = _score("shared", "x/a", campaign_id="c-1")
    score = dataclasses.replace(score, target_repos=("x/a", "x/b"))
    reports = _build_repo_reports(
        [score],
        [_event("shared", repo) for repo in score.target_repos],
        SCAN_DATE,
        RECENT_ANALYSIS_MODE,
    )
    assert {r.full_name: r.campaign_count for r in reports} == {"x/a": 1, "x/b": 0}


def test_account_outside_the_campaign_counts_as_suspicious_for_that_repo() -> None:
    score = dataclasses.replace(
        _score("shared", "x/a", campaign_id="c-1"), target_repos=("x/a", "x/b")
    )
    reports = _build_repo_reports(
        [score], [_event("shared", "x/a"), _event("shared", "x/b")], SCAN_DATE, RECENT_ANALYSIS_MODE
    )
    assert {r.full_name: (r.likely_fake, r.suspicious) for r in reports} == {
        "x/a": (1, 0),
        "x/b": (0, 1),
    }


def test_engagement_history_keeps_only_the_last_thirty_days(tmp_path: Path) -> None:
    ledger = tmp_path / "suspects.jsonl"
    ledger.write_text(
        '{"login":"a","scan_date":"2026-04-17","target_repos":["x/old"]}\n'
        '{"login":"a","scan_date":"2026-04-18","target_repos":["x/edge"]}\n'
        '{"login":"a","scan_date":"2026-05-17","target_repos":["x/new"]}\n'
        '{"login":"b","scan_date":"2026-05-17"}\n',
        encoding="utf-8",
    )
    history = _load_engagement_history(ledger, "2026-05-18")
    assert history == {"a": {"x/edge", "x/new"}, "b": set()}


def test_trending_repos_are_remembered_and_old_records_tolerated(tmp_path: Path) -> None:
    ledger = tmp_path / "repos.jsonl"
    ledger.write_text(
        '{"full_name":"big/a","discovery_sources":["github_trending"]}\n'
        '{"full_name":"x/b","discovery_sources":["github_search_recent"]}\n'
        '{"full_name":"x/old"}\n',
        encoding="utf-8",
    )
    assert _load_trending_repos(ledger) == {"big/a"}


@pytest.mark.parametrize(
    ("ratio", "suspects", "total", "expected"),
    [
        (0.40, 40, 100, "likely_fake"),
        (0.39, 39, 100, "suspicious"),
        (0.19, 79, 100, "clean"),
        (0.0, 299, 300, "suspicious"),
        (0.0, 16, 20, "suspicious"),
        (0.0, 19, 19, "clean"),
        (0.0, 0, 0, "clean"),
    ],
)
def test_repo_classification_boundaries(
    ratio: float, suspects: int, total: int, expected: str
) -> None:
    assert _classify_repo(ratio, suspects, total) == expected
