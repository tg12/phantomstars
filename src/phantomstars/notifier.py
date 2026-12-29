# phantomstars | JS Labs -- https://labs.jamessawyer.co.uk/
# AI Slop Intelligence -- https://labs.jamessawyer.co.uk/ai-slop-intelligence-dashboards/
# Apache-2.0 -- https://github.com/tg12/phantomstars
"""Files at most one issue on each repository rated likely_fake."""

from __future__ import annotations

import logging

import requests

from phantomstars.config import LIFETIME_ANALYSIS_MODE, LOOKBACK_HOURS, MAX_ISSUES_PER_SCAN
from phantomstars.exceptions import RateLimitError
from phantomstars.github_client import GitHubClient
from phantomstars.models import RepoReport

_log = logging.getLogger(__name__)

_TITLE_PREFIX = "[phantomstars"  # shared by every title the bot has used
_ISSUE_TITLE = "[phantomstars] Automated fake-engagement analysis — for information only"
_PHANTOMSTARS_REPO = "tg12/phantomstars"


def _issue_body(report: RepoReport) -> str:
    lifetime = report.analysis_mode == LIFETIME_ANALYSIS_MODE
    window = "lifetime star/fork history" if lifetime else f"{LOOKBACK_HOURS} h window"
    coverage = (
        "complete"
        if lifetime or report.event_sample_complete
        else "incomplete (event limit reached or repository unavailable)"
    )
    return f"""\
> **This issue is for information only.** No action is required, and closing it stops further reports.

[phantomstars](https://github.com/{_PHANTOMSTARS_REPO}) found a group of accounts engaging with \
`{report.full_name}` that also star the same other repositories together. This pattern is common in \
fake star campaigns.

**It does not show who arranged the activity.** Fake accounts also star projects whose owners \
have nothing to do with them.

| Metric | Value |
|--------|-------|
| Scan date | {report.scan_date} |
| Accounts scanned ({window}) | {report.total_scanned} |
| Accounts in the co-starring group | {report.likely_fake} ({report.fakeness_ratio * 100:.1f}%) |
| Event coverage | {coverage} |

If you did not expect this activity, you can \
[report it to GitHub](https://support.github.com/contact/report-abuse).

If this looks wrong, please [tell us](https://github.com/{_PHANTOMSTARS_REPO}/issues/new).
"""


def notify_repo(client: GitHubClient, creator: str, report: RepoReport) -> bool:
    """Open an issue unless one was ever filed here. Return whether one was created."""
    target = report.full_name
    try:
        if client.has_filed_issue(target, creator, _TITLE_PREFIX):
            _log.info("Already reported %s -- skipping", target)
            return False
        number = client.create_issue(target, _ISSUE_TITLE, _issue_body(report), [])
    except requests.HTTPError as exc:
        status = exc.response.status_code if exc.response is not None else 0
        if status in (404, 410, 422):
            _log.info("Issues unavailable on %s (HTTP %d) -- skipping", target, status)
            return False
        raise
    _log.info("Created issue #%d on %s", number, target)
    return True


def notify_all(
    client: GitHubClient,
    reports: list[RepoReport],
    max_issues_per_scan: int = MAX_ISSUES_PER_SCAN,
) -> None:
    """File issues for eligible reports, capped to avoid flooding."""
    if not reports:
        return
    creator = client.authenticated_login()
    created = 0
    for report in reports:
        if created >= max_issues_per_scan:
            _log.warning("Reached the cap of %d new issues", max_issues_per_scan)
            break
        try:
            created += notify_repo(client, creator, report)
        except (RateLimitError, requests.ConnectionError, requests.HTTPError) as exc:
            _log.error("Issue notification failed for %s: %s", report.full_name, exc)
