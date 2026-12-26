"""Tests for GitHub client behavior."""

from __future__ import annotations

import logging
from unittest.mock import MagicMock

import pytest
import requests

from phantomstars.github_client import GitHubClient, _extract_repos_from_reddit_post


def test_batch_fetch_profiles_warns_when_graphql_node_missing(caplog) -> None:
    client = GitHubClient(token="test-token")

    def fake_batch(logins: list[str]) -> dict[str, object]:
        assert logins == ["missing-user"]
        return {}

    client._graphql_user_batch = fake_batch  # type: ignore[method-assign]

    with caplog.at_level(logging.WARNING):
        profiles = client.batch_fetch_profiles(["missing-user"])

    assert profiles == {}
    assert "No GraphQL data for missing-user" in caplog.text


def test_extract_repos_from_reddit_post_deduplicates_owner_repo_links() -> None:
    repos = _extract_repos_from_reddit_post(
        {
            "selftext": (
                "https://github.com/example/project\n"
                "mirror https://github.com/example/project.git\n"
            ),
            "url": "https://github.com/other/repo",
        }
    )

    assert repos == ["example/project", "other/repo"]


def test_fetch_reddit_new_posts_skips_blocked_subreddit(caplog, monkeypatch) -> None:
    client = GitHubClient(token="test-token")
    response = MagicMock()
    response.status_code = 403
    response.raise_for_status.side_effect = requests.HTTPError(response=response)
    get = MagicMock(return_value=response)
    monkeypatch.setattr(requests, "get", get)

    with caplog.at_level(logging.WARNING):
        posts = client._fetch_reddit_new_posts("osinttools")
    assert "Authorization" not in get.call_args.kwargs["headers"]

    assert posts == []
    assert "Skipping Reddit seed source r/osinttools due to HTTP 403" in caplog.text


def test_repository_search_reports_rejected_token(monkeypatch) -> None:
    client = GitHubClient(token="test-token")
    response = requests.Response()
    response.status_code = 401
    monkeypatch.setattr(requests.Session, "get", lambda *args, **kwargs: response)

    with pytest.raises(requests.HTTPError, match=r"GH_TOKEN.*401") as error:
        client.get_new_repos()

    assert "test-token" not in str(error.value)


@pytest.mark.parametrize(("raw_count", "complete"), [(299, True), (300, False)])
def test_raw_event_cap_before_filtering(monkeypatch, raw_count: int, complete: bool) -> None:
    client = GitHubClient("test-token")
    raw = [{"type": "ForkEvent", "actor": {"login": "user"}}] + [{"type": "PushEvent"}] * (
        raw_count - 1
    )
    pages = iter(raw[i : i + 100] for i in range(0, raw_count, 100))
    monkeypatch.setattr(client, "_rest_get", lambda *args, **kwargs: next(pages))
    sample = client.get_recent_engagement("owner/repo")
    assert len(sample.events) == 1
    assert sample.complete is complete


def test_raw_cutoff_on_unrelated_event(monkeypatch) -> None:
    client = GitHubClient("test-token")
    raw = [{"type": "PushEvent", "created_at": "2020-01-01T00:00:00Z"}] * 100
    monkeypatch.setattr(client, "_rest_get", lambda *args, **kwargs: raw)
    assert client.get_recent_engagement("owner/repo").complete


@pytest.mark.parametrize(("remaining", "expected_waits"), [(29, []), (1, []), (0, [65])])
def test_wait_only_when_quota_exhausted(monkeypatch, remaining, expected_waits) -> None:
    response = requests.Response()
    response.status_code = 200
    response.headers.update(
        {
            "X-RateLimit-Resource": "search",
            "X-RateLimit-Remaining": str(remaining),
            "X-RateLimit-Reset": "1060",
        }
    )
    waits = []
    monkeypatch.setattr("time.time", lambda: 1000)
    monkeypatch.setattr("time.sleep", waits.append)
    GitHubClient("test")._check_rate_limit(response)
    assert waits == expected_waits
