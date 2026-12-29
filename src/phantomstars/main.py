# phantomstars | JS Labs -- https://labs.jamessawyer.co.uk/
# AI Slop Intelligence -- https://labs.jamessawyer.co.uk/ai-slop-intelligence-dashboards/
# Apache-2.0 -- https://github.com/tg12/phantomstars
"""Entry point. Reads GH_TOKEN from environment at the system boundary."""

from __future__ import annotations

import dataclasses
import logging
import os
import re
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import requests

from phantomstars.campaigns import detect_campaigns
from phantomstars.config import (
    CAMPAIGN_HISTORY_DAYS,
    EXCLUDED_ISSUE_OWNERS,
    LIFETIME_ANALYSIS_MODE,
    MIN_ACCOUNTS_FOR_SUSPECT_SHARE,
    RECENT_ANALYSIS_MODE,
    REPO_LIKELY_FAKE_RATIO,
    REPO_SUSPECT_SHARE,
    REPO_SUSPICIOUS_RATIO,
    REPOS_FILE,
    SUSPECTS_FILE,
)
from phantomstars.exceptions import TrendingParseError
from phantomstars.github_client import GitHubClient
from phantomstars.heuristics import score_user
from phantomstars.logging_config import setup_logging
from phantomstars.models import (
    DETECTION_RULE,
    AnalysisMode,
    Classification,
    EngagementEvent,
    EngagementSample,
    RepoReport,
    SuspicionScore,
)
from phantomstars.notifier import notify_all
from phantomstars.reporter import update_readme
from phantomstars.storage import append_scan, iter_records, load_allowlist

_log = logging.getLogger(__name__)


def _classify_repo(fakeness_ratio: float, suspects: int, total: int) -> Classification:
    if fakeness_ratio >= REPO_LIKELY_FAKE_RATIO:
        return "likely_fake"
    if fakeness_ratio >= REPO_SUSPICIOUS_RATIO:
        return "suspicious"
    if total >= MIN_ACCOUNTS_FOR_SUSPECT_SHARE and suspects / total >= REPO_SUSPECT_SHARE:
        return "suspicious"
    return "clean"


def _build_repo_reports(
    visible_scores: list[SuspicionScore],
    visible_events: list[EngagementEvent],
    scan_date: str,
    analysis_mode: AnalysisMode,
    scanned_repos: set[str] | None = None,
    historical_likely_fake_dates: dict[str, set[str]] | None = None,
    repo_discovery_sources: dict[str, set[str]] | None = None,
    repo_sample_completeness: dict[str, bool] | None = None,
    allowlisted_by_repo: dict[str, set[str]] | None = None,
) -> list[RepoReport]:
    repo_all_users: dict[str, set[str]] = defaultdict(set)
    for ev in visible_events:
        repo_all_users[ev.repo_full_name].add(ev.user_login)

    repo_likely: dict[str, int] = defaultdict(int)
    repo_suspicious: dict[str, int] = defaultdict(int)
    repo_campaigns: dict[str, set[str]] = defaultdict(set)

    for score in visible_scores:
        if score.classification == "clean":
            continue
        for repo in score.target_repos:
            if repo in score.campaign_ids:
                repo_likely[repo] += 1
            else:
                repo_suspicious[repo] += 1
            repo_campaigns[repo].update(score.campaign_ids.get(repo, ()))

    reports: list[RepoReport] = []
    targeted = (
        scanned_repos if scanned_repos is not None else set(repo_likely) | set(repo_suspicious)
    )
    prior_history = historical_likely_fake_dates or {}
    discovery_sources = repo_discovery_sources or {}
    sample_completeness = repo_sample_completeness or {}
    allowlisted = allowlisted_by_repo or {}
    for repo in targeted:
        repo_users = repo_all_users.get(repo, set())
        total_engagers = len(repo_users)
        likely = repo_likely[repo]
        suspicious = repo_suspicious[repo]
        fakeness_ratio = round(likely / total_engagers, 3) if total_engagers else 0.0
        known_likely_fake = sum(1 for login in repo_users if login in prior_history)
        repeat_offenders = sum(
            1 for login in repo_users if len(prior_history.get(login, set())) >= 2
        )
        known_likely_fake_ratio = (
            round(known_likely_fake / total_engagers, 3) if total_engagers else 0.0
        )
        reports.append(
            RepoReport(
                full_name=repo,
                total_scanned=total_engagers,
                likely_fake=likely,
                suspicious=suspicious,
                fakeness_ratio=fakeness_ratio,
                known_likely_fake=known_likely_fake,
                known_likely_fake_ratio=known_likely_fake_ratio,
                repeat_offenders=repeat_offenders,
                allowlisted_excluded=len(allowlisted.get(repo, set())),
                classification=_classify_repo(fakeness_ratio, likely + suspicious, total_engagers),
                campaign_count=len(repo_campaigns[repo]),
                analysis_mode=analysis_mode,
                scan_date=scan_date,
                discovery_sources=tuple(sorted(discovery_sources.get(repo, set()))),
                event_sample_complete=sample_completeness.get(repo, True),
            )
        )

    return sorted(reports, key=lambda r: r.likely_fake, reverse=True)


def _load_prior_likely_fake_history(path: Path) -> dict[str, set[str]]:
    """Return login -> prior scan dates for accounts the current rule labeled likely_fake."""
    history: dict[str, set[str]] = defaultdict(set)
    for record in iter_records(path):
        if (
            record.get("classification") != "likely_fake"
            or record.get("detection_rule") != DETECTION_RULE
        ):
            continue
        login = str(record.get("login", "")).strip()
        scan_date = str(record.get("scan_date", "")).strip()
        if login and scan_date:
            history[login].add(scan_date)
    return dict(history)


def _load_engagement_history(path: Path, scan_date: str) -> dict[str, set[str]]:
    """Return login -> repositories engaged with during the campaign history window."""
    since = (date.fromisoformat(scan_date) - timedelta(days=CAMPAIGN_HISTORY_DAYS)).isoformat()
    history: dict[str, set[str]] = defaultdict(set)
    for record in iter_records(path):
        if str(record.get("scan_date", "")) >= since:
            history[str(record.get("login", ""))].update(record.get("target_repos", ()))
    return dict(history)


def _load_trending_repos(path: Path) -> set[str]:
    """Return every repository a previous scan found on GitHub Trending."""
    return {
        str(record["full_name"])
        for record in iter_records(path)
        if "github_trending" in record.get("discovery_sources", ())
    }


def _issueable_reports(reports: list[RepoReport], popular_repos: set[str]) -> list[RepoReport]:
    """Keep only likely_fake repositories that are neither popular nor owned by an excluded org."""
    return [
        r
        for r in reports
        if r.classification == "likely_fake"
        and r.full_name not in popular_repos
        and r.full_name.split("/")[0].lower() not in EXCLUDED_ISSUE_OWNERS
    ]


def _read_github_token() -> str:
    token = os.environ.get("GH_TOKEN", "").strip()
    if not token:
        raise RuntimeError("GH_TOKEN is required. Set it in the environment before running.")
    return token


def _scan_client() -> tuple[GitHubClient, bool]:
    """Use a repository-scoped Actions token for analysis when the PAT is unavailable."""
    fallback = os.getenv("PHANTOMSTARS_ACTIONS_TOKEN", "").strip()
    if os.getenv("GH_TOKEN", "").strip() or not fallback:
        client = GitHubClient(_read_github_token())
        try:
            client.verify_access()
        except requests.HTTPError as exc:
            if not fallback or exc.response is None or exc.response.status_code != 401:
                raise
        else:
            return client, True
    _log.warning(
        "GH_TOKEN missing or rejected. Using the Actions token for analysis only. External notifications disabled."
    )
    client = GitHubClient(fallback)
    client.verify_access()
    return client, False


def _parse_target_repo() -> str | None:
    raw = os.environ.get("PHANTOMSTARS_TARGET_REPO", "").strip()
    if not raw:
        return None
    if not re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9_.-]+", raw) or raw.endswith(("/.", "/..")):
        raise ValueError(
            "PHANTOMSTARS_TARGET_REPO must be set as 'owner/repo' when targeting one repo"
        )
    return raw


def _parse_analysis_mode() -> AnalysisMode:
    raw = os.environ.get("PHANTOMSTARS_REQUEST_DEPTH", "").strip().lower()
    if raw in {"", RECENT_ANALYSIS_MODE, "recent-request"}:
        return RECENT_ANALYSIS_MODE
    if raw in {LIFETIME_ANALYSIS_MODE, "lifetime-request"}:
        return LIFETIME_ANALYSIS_MODE
    raise ValueError("PHANTOMSTARS_REQUEST_DEPTH must be 'recent' or 'lifetime' for targeted runs")


def _collect_repo_events(
    client: GitHubClient,
    repo_full_name: str,
    targeted_mode: bool,
    analysis_mode: AnalysisMode,
) -> EngagementSample:
    if analysis_mode == LIFETIME_ANALYSIS_MODE:
        return EngagementSample(client.get_lifetime_engagement(repo_full_name), True)

    events = client.get_recent_engagement(repo_full_name)
    if not events.events and targeted_mode:
        for attempt in range(2, 4):
            _log.warning(
                "No engagement events returned for %s; retrying targeted fetch (%d/3)",
                repo_full_name,
                attempt,
            )
            events = client.get_recent_engagement(repo_full_name)
            if events.events:
                break
    return events


def _filter_allowlisted_events(
    events: list[EngagementEvent],
    allowlist: set[str],
) -> tuple[list[EngagementEvent], dict[str, set[str]]]:
    """Drop allowlisted accounts from event-derived repo metrics and track exclusions."""
    filtered: list[EngagementEvent] = []
    excluded_by_repo: dict[str, set[str]] = defaultdict(set)
    for event in events:
        if event.user_login.lower() in allowlist:
            excluded_by_repo[event.repo_full_name].add(event.user_login.lower())
            continue
        filtered.append(event)
    return filtered, dict(excluded_by_repo)


def _write_step_summary(
    suspects: list[SuspicionScore],
    repo_reports: list[RepoReport],
    scan_date: str,
    analysis_mode: AnalysisMode,
) -> None:
    """Write a formatted markdown report to $GITHUB_STEP_SUMMARY if running in Actions."""
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not summary_path:
        return

    likely_count = sum(1 for s in suspects if s.classification == "likely_fake")
    suspicious_count = sum(1 for s in suspects if s.classification == "suspicious")
    campaign_count = sum(report.campaign_count for report in repo_reports)
    high_risk_repos = [r for r in repo_reports if r.classification == "likely_fake"]

    lines = [
        f"## Phantom Stars Scan — {scan_date}",
        "",
        "| Metric | Value |",
        "|--------|-------|",
        f"| Analysis mode | `{analysis_mode}` |",
        f"| Likely fake accounts | **{likely_count}** |",
        f"| Suspicious accounts | {suspicious_count} |",
        f"| Campaigns detected | **{campaign_count}** |",
        f"| Repos targeted | {len(repo_reports)} |",
        f"| High-risk repos (fakeness ≥ 40%) | **{len(high_risk_repos)}** |",
        "",
    ]

    if repo_reports:
        lines += [
            "### Most-targeted repos",
            "",
            "| Repo | Engagers | Likely Fake | Known Fake % | Fakeness % | Campaigns | Coverage |",
            "|------|----------|-------------|--------------|------------|-----------|----------|",
        ]
        for r in repo_reports[:15]:
            pct = f"{r.fakeness_ratio * 100:.1f}%"
            known_pct = f"{r.known_likely_fake_ratio * 100:.1f}%"
            flag = " :warning:" if r.classification == "likely_fake" else ""
            coverage = "complete" if r.event_sample_complete else "incomplete"
            lines.append(
                f"| [{r.full_name}](https://github.com/{r.full_name}){flag}"
                f" | {r.total_scanned} | {r.likely_fake} | {known_pct}"
                f" | {pct} | {r.campaign_count} | {coverage} |"
            )
        lines.append("")

    if campaign_count > 0:
        campaign_sizes: dict[str, int] = defaultdict(int)
        for s in suspects:
            for ids in s.campaign_ids.values():
                for campaign in ids:
                    campaign_sizes[campaign] += 1

        lines += [
            "### Active campaigns",
            "",
            "| Campaign ID | Members |",
            "|-------------|---------|",
        ]
        for cid, size in sorted(campaign_sizes.items(), key=lambda x: x[1], reverse=True)[:10]:
            lines.append(f"| `{cid}` | {size} |")
        lines.append("")

    lines += [
        "---",
        "*phantomstars performs read-only analysis of public GitHub data.*"
        " *All findings are probabilistic. This workflow may open one issue"
        " on a repository rated likely_fake.*",
    ]

    Path(summary_path).write_text("\n".join(lines) + "\n", encoding="utf-8")
    _log.info("GitHub Actions step summary written (%d lines)", len(lines))


def main() -> None:
    """Run the full daily or targeted phantomstars scan pipeline."""
    setup_logging()
    scan_date = datetime.now(UTC).date().isoformat()
    scan_id = uuid4().hex
    _log.info("Scan ID %s", scan_id)
    suspects_path = Path(SUSPECTS_FILE)
    repos_path = Path(REPOS_FILE)
    client, can_notify = _scan_client()
    target_repo = _parse_target_repo()
    analysis_mode = _parse_analysis_mode() if target_repo is not None else RECENT_ANALYSIS_MODE
    prior_likely_fake_history = _load_prior_likely_fake_history(suspects_path)
    _log.info("Prior likely_fake accounts in ledger: %d", len(prior_likely_fake_history))

    # 1. Collect repos to scan from both sources, or force one target repo.
    repo_set: set[str] = set()
    repo_discovery_sources: dict[str, set[str]] = defaultdict(set)
    if target_repo is not None:
        repo_set.add(target_repo)
        repo_discovery_sources[target_repo].add("targeted")
        _log.info("Targeted repo mode enabled: %s (%s)", target_repo, analysis_mode)
    else:
        try:
            trending = client.get_trending_repos()
            repo_set.update(trending)
            for repo in trending:
                repo_discovery_sources[repo].add("github_trending")
            _log.info("Trending: %d repos", len(trending))
        except TrendingParseError as exc:
            _log.error("Trending scrape failed: %s -- falling back to search only", exc)

        new_repos = client.get_new_repos()
        repo_set.update(new_repos)
        for repo in new_repos:
            repo_discovery_sources[repo].add("github_search_recent")
        _log.info("New repos (recent): %d repos", len(new_repos))
        reddit_repos = client.get_reddit_seed_repos()
        for repo, sources in reddit_repos.items():
            repo_set.add(repo)
            repo_discovery_sources[repo].update(sources)
        _log.info("Reddit-seeded repos: %d repos", len(reddit_repos))
        _log.info("Total repos to scan: %d", len(repo_set))

    # 2. Collect engagement events across all repos
    flat_events: list[EngagementEvent] = []
    repo_sample_completeness: dict[str, bool] = {}
    for repo in sorted(repo_set):
        _log.info("Scanning events: %s", repo)
        events = _collect_repo_events(
            client,
            repo,
            targeted_mode=target_repo is not None,
            analysis_mode=analysis_mode,
        )
        flat_events.extend(events.events)
        repo_sample_completeness[repo] = events.complete
    _log.info("Total engagement events: %d", len(flat_events))

    allowlist = load_allowlist()
    filtered_events, allowlisted_by_repo = _filter_allowlisted_events(flat_events, allowlist)
    # 3. Fetch user profiles for unique logins
    logins = list({ev.user_login for ev in filtered_events})
    _log.info("Unique users to profile: %d", len(logins))
    if analysis_mode == LIFETIME_ANALYSIS_MODE:
        profiles = client.batch_fetch_profiles_for_lifetime(logins)
    else:
        profiles = client.batch_fetch_profiles(logins)
    _log.info("Profiles fetched: %d", len(profiles))

    # 4. Score every user
    scores: dict[str, SuspicionScore] = {
        login: score_user(profile, scan_date, analysis_mode) for login, profile in profiles.items()
    }

    # 5. Detect campaigns
    popular_repos = _load_trending_repos(repos_path) | {
        repo for repo, sources in repo_discovery_sources.items() if "github_trending" in sources
    }
    campaign_map = detect_campaigns(
        filtered_events,
        scores,
        _load_engagement_history(suspects_path, scan_date),
        popular_repos,
    )
    _log.info(
        "Campaign members: %d across %d campaigns",
        len(campaign_map),
        len({cid for repos in campaign_map.values() for ids in repos.values() for cid in ids}),
    )

    # 6. Build login -> repos mapping from events
    login_repos: dict[str, list[str]] = defaultdict(list)
    for ev in filtered_events:
        if ev.repo_full_name not in login_repos[ev.user_login]:
            login_repos[ev.user_login].append(ev.repo_full_name)

    # 7. Rebuild scores with campaign IDs and target_repos (SuspicionScore is frozen)
    visible_scores: list[SuspicionScore] = [
        dataclasses.replace(
            score,
            classification="likely_fake" if login in campaign_map else score.classification,
            campaign_ids=campaign_map.get(login, {}),
            target_repos=tuple(sorted(login_repos.get(login, []))),
        )
        for login, score in scores.items()
    ]

    # 8. Persist suspects only -- skip allowlisted accounts
    suspects = [s for s in visible_scores if s.classification != "clean"]
    _log.info(
        "Suspects: %d likely_fake, %d suspicious",
        sum(1 for s in suspects if s.classification == "likely_fake"),
        sum(1 for s in suspects if s.classification == "suspicious"),
    )

    # 9. Produce per-repo intelligence
    repo_reports = _build_repo_reports(
        visible_scores,
        filtered_events,
        scan_date,
        analysis_mode,
        scanned_repos=repo_set if target_repo is not None else None,
        historical_likely_fake_dates=prior_likely_fake_history,
        repo_discovery_sources=dict(repo_discovery_sources),
        repo_sample_completeness=repo_sample_completeness,
        allowlisted_by_repo=allowlisted_by_repo,
    )
    _log.info(
        "Repo reports: %d targeted repos (%d likely_fake classification)",
        len(repo_reports),
        sum(1 for r in repo_reports if r.classification == "likely_fake"),
    )
    append_scan(suspects, suspects_path, scan_id)
    append_scan(repo_reports, repos_path, scan_id)

    # 10. Update README dashboard
    update_readme(suspects_path, repos_path)

    # 11. File at most one issue per likely_fake repository
    issueable_reports = _issueable_reports(repo_reports, popular_repos)
    _log.info("%d of %d repos are eligible for an issue", len(issueable_reports), len(repo_reports))
    if can_notify and os.getenv("PHANTOMSTARS_NOTIFY") != "false":
        notify_all(client, issueable_reports)

    # 12. Write GitHub Actions step summary
    _write_step_summary(suspects, repo_reports, scan_date, analysis_mode)

    _log.info("Scan complete for %s", scan_date)


if __name__ == "__main__":
    main()
