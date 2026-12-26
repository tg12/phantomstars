# phantomstars | JS Labs -- https://labs.jamessawyer.co.uk/
# AI Slop Intelligence -- https://labs.jamessawyer.co.uk/ai-slop-intelligence-dashboards/
# Apache-2.0 -- https://github.com/tg12/phantomstars
"""README dashboard injector. Rewrites content between marker comments."""

from __future__ import annotations

import logging
from collections import defaultdict
from pathlib import Path

from phantomstars.config import README_END_MARKER, README_PATH, README_START_MARKER
from phantomstars.storage import load_all

_log = logging.getLogger(__name__)

_REPO_START_MARKER = "<!-- REPO_STATS:START -->"
_REPO_END_MARKER = "<!-- REPO_STATS:END -->"

_DAILY_HEADER = (
    "| Date | Scanned | Likely Fake | Suspicious | Campaigns | New Fakes (24h) |\n"
    "|------|---------|-------------|------------|-----------|-----------------|"
)

_REPO_TABLE_HEADER = (
    "| Repo | Engagers | Likely Fake | Known Fake % | Fakeness % | Campaigns | Coverage | Sources |\n"
    "|------|----------|-------------|--------------|------------|-----------|----------|---------|"
)

Record = dict[str, object]


def _format_percent(value: object) -> str:
    """Return a normalized percentage string for float-like dashboard values."""
    numeric = value if isinstance(value, float) else float(str(value))
    return f"{numeric * 100:.1f}%"


def _latest_scans(
    suspects: list[Record], reports: list[Record]
) -> tuple[list[Record], list[Record]]:
    """Use the last published scan for each date, including scans with zero suspects."""
    latest = {r["scan_date"]: r.get("scan_id") for r in reports}
    return (
        [r for r in suspects if r.get("scan_id") == latest.get(r["scan_date"])],
        [r for r in reports if r.get("scan_id") == latest[r["scan_date"]]],
    )


def _build_daily_table(records: list[Record], repo_records: list[Record]) -> str:
    counts: dict[str, int] = defaultdict(int)
    latest = {(str(r["scan_date"]), str(r["full_name"])): r for r in repo_records}
    for report in latest.values():
        counts[str(report["scan_date"])] += int(str(report["campaign_count"]))
    by_date: dict[str, dict[str, Record]] = defaultdict(dict)
    for r in records:
        date = str(r.get("scan_date", "unknown"))
        by_date[date][str(r["login"])] = r

    all_dates = sorted(by_date.keys())
    visible_dates = set(all_dates[-30:])
    seen_likely_fake_logins: set[str] = set()
    rows = []
    for date in all_dates:
        day = by_date[date].values()
        likely_fake_logins = {
            str(r["login"]) for r in day if r.get("classification") == "likely_fake"
        }
        new_fakes = len(likely_fake_logins - seen_likely_fake_logins)
        seen_likely_fake_logins.update(likely_fake_logins)

        scanned = len(day)
        likely = len(likely_fake_logins)
        suspicious = sum(1 for r in day if r.get("classification") == "suspicious")
        campaigns = counts[date]
        if date in visible_dates:
            rows.append(
                f"| {date} | {scanned} | {likely} | {suspicious} | {campaigns} | {new_fakes} |"
            )

    rows.reverse()
    if not rows:
        return f"{_DAILY_HEADER}\n| -- | -- | -- | -- | -- | -- |"
    return f"{_DAILY_HEADER}\n" + "\n".join(rows)


def _build_repo_table(repo_records: list[Record], scan_date: str) -> str:
    today = {str(r["full_name"]): r for r in repo_records if r.get("scan_date") == scan_date}
    if not today:
        return f"{_REPO_TABLE_HEADER}\n| *No data for {scan_date}* | — | — | — | — | — | — | — |"

    today_sorted = sorted(
        today.values(),
        key=lambda r: (r.get("likely_fake", 0), r.get("fakeness_ratio", 0.0)),
        reverse=True,
    )[:25]

    rows = []
    for r in today_sorted:
        repo = r.get("full_name", "unknown")
        total = r.get("total_scanned", 0)
        likely = r.get("likely_fake", 0)
        known_pct = _format_percent(r.get("known_likely_fake_ratio", 0.0))
        pct = _format_percent(r.get("fakeness_ratio", 0.0))
        campaigns = r.get("campaign_count", 0)
        coverage = "complete" if r.get("event_sample_complete", True) else "incomplete"
        discovery_sources = r.get("discovery_sources", ())
        sources = (
            ", ".join(discovery_sources) if isinstance(discovery_sources, (tuple, list)) else "--"
        )
        sources = sources or "--"
        rows.append(
            f"| {repo} | {total} | {likely} | {known_pct} | {pct} | {campaigns} |"
            f" {coverage} | {sources} |"
        )

    return f"{_REPO_TABLE_HEADER}\n" + "\n".join(rows)


def _inject_block(content: str, start: str, end: str, block: str) -> str:
    if start not in content:
        _log.warning("README marker '%s' not found; skipping block", start)
        return content
    s = content.index(start)
    e = content.index(end) + len(end)
    return content[:s] + f"{start}\n{block}\n{end}" + content[e:]


def update_readme(
    suspects_path: Path,
    repos_path: Path | None = None,
    readme_path: Path = Path(README_PATH),
) -> None:
    """Refresh README dashboard blocks from the append-only data ledgers."""
    if not readme_path.exists():
        _log.warning("README not found at %s", readme_path)
        return

    content = readme_path.read_text(encoding="utf-8")

    suspect_records = load_all(suspects_path)
    repo_records = load_all(repos_path) if repos_path is not None and repos_path.exists() else []
    suspect_records, repo_records = _latest_scans(suspect_records, repo_records)
    daily_table = _build_daily_table(suspect_records, repo_records)
    content = _inject_block(content, README_START_MARKER, README_END_MARKER, daily_table)

    if repo_records:
        scan_date = max(str(r["scan_date"]) for r in repo_records)
        repo_table = _build_repo_table(repo_records, scan_date)
        content = _inject_block(content, _REPO_START_MARKER, _REPO_END_MARKER, repo_table)

    readme_path.write_text(content, encoding="utf-8")
    _log.info("README dashboard updated")
