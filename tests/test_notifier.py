"""Tests for when and what the bot files on other people's repositories."""

from __future__ import annotations

import dataclasses
from typing import Any

import pytest
import requests

from phantomstars.config import RECENT_ANALYSIS_MODE
from phantomstars.github_client import GitHubClient
from phantomstars.main import _issueable_reports
from phantomstars.models import RepoReport
from phantomstars.notifier import _issue_body, notify_all

REPORT = RepoReport(
    full_name="owner/repo",
    total_scanned=100,
    likely_fake=60,
    suspicious=3,
    fakeness_ratio=0.6,
    known_likely_fake=2,
    known_likely_fake_ratio=0.02,
    repeat_offenders=1,
    allowlisted_excluded=2,
    classification="likely_fake",
    campaign_count=1,
    analysis_mode=RECENT_ANALYSIS_MODE,
    scan_date="2026-05-19",
    discovery_sources=("github_search_recent",),
    event_sample_complete=False,
)


class StubClient(GitHubClient):
    def __init__(self, issues: dict[str, list[dict[str, Any]]], status: int | None = None) -> None:
        self.issues = issues
        self.status = status
        self.created: list[str] = []

    def _rest_get(self, url: str, params: Any = None, headers: Any = None) -> Any:
        if url.endswith("/user"):
            return {"login": "reporter"}
        assert params["state"] == "all"
        assert params["creator"] == "reporter"
        if self.status:
            response = requests.Response()
            response.status_code = self.status
            raise requests.HTTPError(response=response)
        items = self.issues.get(url.split("/repos/")[1].removesuffix("/issues"), [])
        return items[(params["page"] - 1) * 100 : params["page"] * 100]

    def create_issue(self, owner_repo: str, title: str, body: str, labels: list[str]) -> int:
        self.created.append(owner_repo)
        return 1


def test_issue_states_the_limits_of_the_evidence() -> None:
    body = _issue_body(REPORT)
    assert "does not show who arranged" in body
    assert "closing it stops further reports" in body
    assert "60 (60.0%)" in body
    assert "incomplete" in body


def test_files_on_a_repo_never_reported_before() -> None:
    client = StubClient({})
    notify_all(client, [REPORT])
    assert client.created == ["owner/repo"]


@pytest.mark.parametrize("state", ["open", "closed"])
@pytest.mark.parametrize(
    "title",
    [
        "[phantomstars] Fake engagement detected on this repository",
        "[phantomstars bot] Automated scan",
    ],
)
def test_never_files_twice_even_after_the_first_was_closed(state: str, title: str) -> None:
    client = StubClient({"owner/repo": [{"title": title, "state": state}]})
    notify_all(client, [REPORT])
    assert client.created == []


def test_finds_a_previous_report_beyond_the_first_page() -> None:
    older = [{"title": "unrelated"}] * 100
    client = StubClient({"owner/repo": [*older, {"title": "[phantomstars] old"}]})
    notify_all(client, [REPORT])
    assert client.created == []


@pytest.mark.parametrize("status", [404, 410, 500])
def test_does_not_file_when_previous_reports_cannot_be_checked(status: int) -> None:
    client = StubClient({}, status)
    notify_all(client, [REPORT])
    assert client.created == []


def test_cap_counts_only_new_issues() -> None:
    reports = [dataclasses.replace(REPORT, full_name=f"owner/r{i}") for i in range(4)]
    client = StubClient({"owner/r0": [{"title": "[phantomstars] old"}]})
    notify_all(client, reports, max_issues_per_scan=2)
    assert client.created == ["owner/r1", "owner/r2"]


@pytest.mark.parametrize(
    "report",
    [
        dataclasses.replace(REPORT, classification="clean", fakeness_ratio=0.1),
        dataclasses.replace(REPORT, classification="suspicious", fakeness_ratio=0.3),
        dataclasses.replace(REPORT, full_name="NVIDIA/warp"),
        dataclasses.replace(REPORT, full_name="popular/project"),
    ],
)
def test_clean_suspicious_excluded_and_popular_repos_are_never_issueable(
    report: RepoReport,
) -> None:
    assert _issueable_reports([REPORT, report], {"popular/project"}) == [REPORT]
