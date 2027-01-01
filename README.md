<p align="center">
  <img src="https://img.shields.io/badge/phantomstars-v0.1.0-blueviolet?style=for-the-badge" alt="phantomstars">
  <img src="https://img.shields.io/badge/python-3.13-blue?style=for-the-badge" alt="Python 3.13">
  <img src="https://img.shields.io/badge/license-Apache--2.0-green?style=for-the-badge" alt="Apache 2.0">
  <img src="https://img.shields.io/badge/CI-GitHub%20Actions-orange?style=for-the-badge" alt="GitHub Actions">
  <img src="https://img.shields.io/badge/runs-daily-brightgreen?style=for-the-badge" alt="Daily">
</p>

<h1 align="center">phantomstars</h1>
<p align="center"><strong>Automated detection and tracking of fake engagement on GitHub</strong></p>
<p align="center">
  A <a href="https://labs.jamessawyer.co.uk/">JS Labs</a> project &mdash;
  part of the <a href="https://labs.jamessawyer.co.uk/ai-slop-intelligence-dashboards/">AI Slop Intelligence</a> initiative.<br>
  Runs every day. Scores every suspicious account. Detects coordinated bot campaigns.<br>
  Tells maintainers once, and only when the evidence is strong.
</p>

---

<p align="center"><strong>Support this project</strong></p>

<p align="center">
  <code>BTC</code> &nbsp; <code>3QjWqhQbHdHgWeYHTpmorP8Pe1wgDjJy54</code><br>
  <code>ETH</code> &nbsp; <code>0x5851e6145F4773d1585b8686095FB16E368a4dA1</code><br>
  <code>ZEC</code> &nbsp; <code>t1KSR5YkNPbjqRSCoLKo5AddFWdm9Kzxh1B</code>
</p>

---

## Why this exists

GitHub stars are a trust signal. They are how developers decide what to evaluate, what to depend on, and what to recommend. That signal is being systematically corrupted.

During the AI boom of 2024-2026, an industry of bot farms emerged to manufacture credibility for low-quality, often malicious repositories. A project with 800 stars in 48 hours reads as legitimate to a developer scanning search results. That's the point. The goal of fake engagement isn't the stars themselves; it's the social proof those stars produce, and the downstream decisions that social proof influences.

The pattern is identifiable. Accounts created the same week, no bio, no followers, no original repositories, starring the same 15 repos within a 2-hour window. Not one campaign, but dozens running simultaneously, every day, across thousands of accounts. The data shows repos where 185 out of 185 engagers are bots. A 100% fakeness ratio. Entire trending placements built on nothing.

**phantomstars** was built because this problem is tractable. The signal-to-noise ratio in GitHub's public API is, for now, still high enough that coordinated campaigns leave clear fingerprints. This project reads those fingerprints, publishes the raw data, and tells maintainers when the evidence is strong.

This is part of the broader [AI Slop Intelligence](https://labs.jamessawyer.co.uk/ai-slop-intelligence-dashboards/) work at [JS Labs](https://labs.jamessawyer.co.uk/), ongoing research into the mechanics and measurable effects of low-quality AI-generated content flooding developer ecosystems. Fake engagement isn't a peripheral issue. It's the distribution mechanism that gets slop in front of real users.

---

## What it does

**phantomstars** runs a daily GitHub Actions job that:

1. Scrapes the [GitHub Trending](https://github.com/trending) page for repos gaining stars today
2. Queries the GitHub Search API for repos created in the last **7 days** with sudden star activity (the wider window catches multi-day campaigns missed by 24h-only scans)
3. Seeds additional candidate repos from recent Reddit posts in `r/osinttools` and `r/coolgithubprojects` by extracting GitHub repo links from the last **2 days**
4. Pulls recent engagement events (stars, forks) via the Events API (last 24 hours per repo)
5. Fetches the full profile of every engaging account via GraphQL: **account creation date**, follower/following counts, bio, repo history
6. Scores every account against a composite heuristics model: account age, profile completeness, repository patterns, and activity history
7. Detects **coordinated campaigns** by co-starring: groups of accounts that keep starring the same repositories together
8. Applies the false-positive allowlist before ledger writes, repo-level ratios, dashboards, and notifications so every visible metric uses the same population
9. Appends all suspects to an append-only JSONL ledger committed back to this repo
10. Publishes a per-repo intelligence feed showing which repos are being targeted, which discovery sources found them, and whether the Events API window was complete or incomplete
11. Opens **at most one GitHub issue** on a repo rated `likely_fake`, and never on a repo that has appeared on GitHub Trending
12. Writes a formatted scan report to the GitHub Actions job summary

No servers. No databases. No infrastructure bill.

---

## Frequently asked questions

### Does it notify the targeted repo?

**Only when the evidence is strong, and only once.** An issue is opened when a co-starring group makes up at least 40% of the accounts scanned on a repo. It gives totals only and names no accounts.

No issue is opened on a repo that has appeared on GitHub Trending, that belongs to an excluded organisation, or that has ever had a phantomstars issue. Closing the issue is a permanent opt-out.

If issues are disabled on a targeted repo, the notification is skipped silently and recorded in the scan log.

### Can I request a check for one specific repository?

Yes.

- For a normal one-off check, submit a repo in `owner/repo` form and run a targeted scan.
- For a lifetime audit request, use the one-off lifetime mode. It is separate from the daily scan.

Why the split:

- The normal scan model is designed for recent public engagement and low operator cost.
- A lifetime audit can involve tens of thousands of stars and thousands of forks on larger repos.
- That is feasible for one-off investigation, but it is too expensive and too slow for the default daily path.
- Lifetime requests therefore run only in explicit one-off mode with guardrails.

### Can I report a false positive?

Yes. If your account appears in `data/suspects.jsonl` and you believe the classification is incorrect, [open a false positive issue](../../issues/new?template=false_positive.yml) using the provided template. Reports are reviewed manually before any allowlist addition. The allowlist is stored in `data/allowlist.txt`; accounts listed there are excluded from all future scans and from the suspects ledger.

### What is the campaign ID?

A campaign ID (e.g. `c-a3f9b2e1`) is a **deterministic 8-character hex fingerprint** derived from the SHA-256 hash of the sorted set of member logins in that campaign. The same group of accounts will produce the same campaign ID across independent scan runs, enabling longitudinal tracking. It is not a repo name, a username, or any external identifier.

**Stability:** the ID is stable as long as the campaign's member set is unchanged. If bots are added or suspended between scans, the ID changes because the membership changed. This is expected and reflects real-world drift in bot farm composition.

### Does it check account creation dates?

Yes. Every account's creation date is fetched from the GitHub GraphQL API (`createdAt` field) and stored in each suspect record as `account_created_at`. It feeds the account age score. A new account can be rated `suspicious`, but never `likely_fake`, on its profile alone.

### How confident is it?

The rule was chosen on scans from 17 May to 5 June 2026 and tested on scans from 6 to 16 June, using only data available at each scan. The outcome was whether a repo still existed on 29 December 2026.

| Held-out repos with 20 or more engagers | Previous `likely_fake` rating | Co-starring rule |
|---|---:|---:|
| Flagged as `likely_fake` | 67 | 117 |
| Of those, since gone | 91% | 85% |
| Share of all since-gone repos caught | 38% | 62% |
| Trending repos flagged | 0 of 85 | 0 of 85 |

A repo can disappear for other reasons, so this is a proxy for being fake. The signal is weaker for individual accounts than for repos, so treat account labels as leads.

The data is always probabilistic. The issue bodies say so explicitly. The goal is to give maintainers the signal and the raw evidence to make their own judgement.

---

## Live dashboard

<!-- STATS:START -->
| Date | Scanned | Likely Fake | Suspicious | Campaigns | New Fakes (24h) |
|------|---------|-------------|------------|-----------|-----------------|
| 2027-01-01 | 2173 | 202 | 1971 | 39 | 176 |
| 2026-12-31 | 2593 | 10 | 2583 | 1 | 3 |
| 2026-12-30 | 2659 | 31 | 2628 | 2 | 22 |
| 2026-12-29 | 1848 | 444 | 1404 | 979 | 406 |
| 2026-12-28 | 1885 | 455 | 1430 | 681 | 437 |
| 2026-12-27 | 1927 | 340 | 1587 | 1011 | 315 |
| 2026-12-26 | 2114 | 371 | 1743 | 1047 | 371 |
| 2026-06-16 | 1846 | 221 | 1625 | 118 | 190 |
| 2026-06-15 | 2274 | 418 | 1856 | 131 | 397 |
| 2026-06-14 | 1953 | 355 | 1598 | 109 | 310 |
| 2026-06-13 | 2012 | 301 | 1711 | 115 | 251 |
| 2026-06-12 | 2298 | 336 | 1962 | 109 | 300 |
| 2026-06-11 | 1957 | 385 | 1572 | 109 | 356 |
| 2026-06-10 | 2043 | 687 | 1356 | 90 | 665 |
| 2026-06-09 | 2199 | 690 | 1509 | 102 | 632 |
| 2026-06-08 | 1913 | 450 | 1463 | 103 | 424 |
| 2026-06-07 | 1797 | 658 | 1139 | 85 | 618 |
| 2026-06-06 | 2625 | 712 | 1913 | 92 | 620 |
| 2026-06-05 | 2403 | 673 | 1730 | 115 | 617 |
| 2026-06-04 | 2237 | 441 | 1796 | 109 | 367 |
| 2026-06-03 | 2331 | 488 | 1843 | 128 | 431 |
| 2026-06-02 | 2795 | 773 | 2022 | 144 | 616 |
| 2026-06-01 | 2490 | 533 | 1957 | 130 | 355 |
| 2026-05-31 | 2302 | 458 | 1844 | 115 | 280 |
| 2026-05-30 | 2576 | 530 | 2046 | 111 | 357 |
| 2026-05-29 | 2838 | 733 | 2105 | 137 | 369 |
| 2026-05-28 | 2748 | 694 | 2054 | 116 | 396 |
| 2026-05-27 | 2193 | 560 | 1633 | 140 | 491 |
| 2026-05-26 | 1930 | 236 | 1694 | 119 | 190 |
| 2026-05-25 | 1526 | 214 | 1312 | 112 | 158 |
<!-- STATS:END -->

---

## Today's most-targeted repos

<!-- REPO_STATS:START -->
| Repo | Engagers | Likely Fake | Known Fake % | Fakeness % | Campaigns | Coverage | Sources |
|------|----------|-------------|--------------|------------|-----------|----------|---------|
| longwallace22/easeus-todo-backup-home-14 | 82 | 82 | 0.0% | 100.0% | 1 | complete | github_search_recent |
| oksanarao65/softperfect-world-time-pro | 80 | 80 | 0.0% | 100.0% | 1 | complete | github_search_recent |
| arkady-lab47/epic-games-launcher-latest | 79 | 79 | 0.0% | 100.0% | 1 | complete | github_search_recent |
| janicearaujo/yuzu-mainline-1800 | 79 | 79 | 0.0% | 100.0% | 1 | complete | github_search_recent |
| tomas-chauhan/xplorer2-pro-5 | 79 | 79 | 0.0% | 100.0% | 1 | complete | github_search_recent |
| Forgeserversmall8/magix-movie-studio-2026-platinum-full | 79 | 78 | 0.0% | 98.7% | 1 | complete | github_search_recent |
| Angelaonline9/mypaint-portable | 76 | 76 | 0.0% | 100.0% | 1 | complete | github_search_recent |
| busragonzalez40/thunderbird-128-esr | 76 | 76 | 0.0% | 100.0% | 1 | complete | github_search_recent |
| egorhuang61/hidata-pro-portable | 75 | 75 | 0.0% | 100.0% | 1 | complete | github_search_recent |
| alexandernet8891/titan-ftp-server-enterprise | 75 | 75 | 0.0% | 100.0% | 1 | complete | github_search_recent |
| k4vya-mukherjee/smcfancontrol-portable-mac | 76 | 75 | 0.0% | 98.7% | 1 | complete | github_search_recent |
| Stonemerge/axure-rp-11-team | 74 | 74 | 0.0% | 100.0% | 1 | complete | github_search_recent |
| cachenewcool5712/driverpack-network | 73 | 73 | 0.0% | 100.0% | 1 | complete | github_search_recent |
| radhamedina5216/plex-media-server-pass | 73 | 73 | 0.0% | 100.0% | 1 | complete | github_search_recent |
| Open-debug-lake-2182/driver-updater-plus | 74 | 73 | 0.0% | 98.6% | 1 | complete | github_search_recent |
| rajivbrooks73/photorec-testdisk-portable-7-3 | 72 | 72 | 0.0% | 100.0% | 1 | complete | github_search_recent |
| richardnet49/pcmark-10-professional-edition | 72 | 72 | 0.0% | 100.0% | 1 | complete | github_search_recent |
| nicholasagarwal/reallusion-skingen-plugin | 72 | 72 | 0.0% | 100.0% | 1 | complete | github_search_recent |
| jonathan-price-8/eclipse-jee-2024-12 | 71 | 71 | 0.0% | 100.0% | 1 | complete | github_search_recent |
| Parkerjudith1991/clonebox-windows-2 | 70 | 70 | 0.0% | 100.0% | 1 | complete | github_search_recent |
| Songalberto/simpleocr-pro | 70 | 70 | 0.0% | 100.0% | 1 | complete | github_search_recent |
| KusumaBrenda/gilftpd-portable | 68 | 68 | 0.0% | 100.0% | 1 | complete | github_search_recent |
| jordan-kenneth1/dbeaver-ultimate-24-full | 67 | 67 | 0.0% | 100.0% | 1 | complete | github_search_recent |
| pstpn/bloody | 274 | 67 | 4.7% | 24.5% | 1 | incomplete | github_search_recent |
| CherylEllis/forklift-4-mac | 65 | 65 | 0.0% | 100.0% | 1 | complete | github_search_recent |
<!-- REPO_STATS:END -->

---

## Scoring model

Each account receives a composite suspicion score (0.0 = clean, 1.0 = likely fake) from four signals:

| Signal | Weight | Measurement |
|--------|--------|-------------|
| Account age | 35% | `< 2 days` → 1.00 &middot; `< 7 days` → 0.90 &middot; `< 30 days` → 0.55 &middot; `< 90 days` → 0.20 &middot; older → 0.00 |
| Profile completeness | 30% | Points for: no bio (+0.25), no location (+0.15), no company (+0.10), zero followers (+0.30), zero following (+0.10), bot-pattern username (+0.20) |
| Repository pattern | 25% | Zero repos → 0.90 &middot; all repos are forks → 0.80 &middot; >85% fork ratio → 0.55 |
| Activity history | 10% | Accounts >14 days old with zero repos + zero social graph → 0.80 (ghost accounts). Zero repos only → 0.60. All-forks + no social graph → 0.50 |

**Classification thresholds:**

| Score | Classification |
|-------|---------------|
| Any, as a member of a campaign | `likely_fake` |
| &ge; 0.45 | `suspicious` |
| < 0.45 | `clean` (not stored) |

### Campaign detection

A **campaign** on a repo is a group of at least 10 suspicious accounts that also share other repos. Each member must have engaged with at least 2 other repos that 10 or more of the repo's suspicious accounts also engaged with, in this scan or the previous 30 days.

Repos that have appeared on GitHub Trending never count as shared evidence, because unrelated people star them together.

A repo is rated `likely_fake` when campaign members are at least 40% of the accounts scanned, and `suspicious` at 20%. A repo with 20 or more accounts scanned is also `suspicious` when at least 80% of them are suspects, which catches single-use accounts. That rating never opens an issue. The highest share seen on a trending repo was 57%.

**Why co-starring:** a real newcomer often has an empty profile, so profile signals and bursts of activity mostly measure popularity. Newcomers don't share a starring history with each other. Accounts run by the same operator do.

Records written under this rule carry `"detection_rule": "co_starring"`. Earlier records used profile scores and a 3-hour window, so their `likely_fake` labels and campaign counts are not comparable.

---

## Data format

All findings are committed to [`data/suspects.jsonl`](data/suspects.jsonl) and [`data/repos.jsonl`](data/repos.jsonl), one JSON record per line, append-only. The GitHub Actions job summary (visible in the Actions UI after each run) provides a formatted per-scan report.

Each scan writes a shared `scan_id` to both ledgers. The dashboard uses the latest published scan for each UTC date. Earlier runs remain in the append-only ledgers.

**suspects.jsonl** — one record per flagged account per scan:
```json
{
  "scan_id": "708a6e4cd7ab49a49d3f7659e1932456",
  "login": "user98432",
  "account_age_score": 0.9,
  "profile_score": 0.8,
  "repo_pattern_score": 0.8,
  "activity_score": 0.85,
  "composite": 0.842,
  "classification": "likely_fake",
  "campaign_ids": {"owner/repo-a": ["c-a3f9b2e1"]},
  "scan_date": "2026-05-17",
  "account_created_at": "2026-05-15",
  "target_repos": ["owner/repo-a", "owner/repo-b"],
  "detection_rule": "co_starring"
}
```

**repos.jsonl** — one record per targeted repo per scan:
```json
{
  "scan_id": "708a6e4cd7ab49a49d3f7659e1932456",
  "full_name": "owner/suspicious-repo",
  "total_scanned": 87,
  "likely_fake": 62,
  "suspicious": 18,
  "known_likely_fake": 27,
  "known_likely_fake_ratio": 0.310,
  "repeat_offenders": 11,
  "allowlisted_excluded": 3,
  "fakeness_ratio": 0.713,
  "classification": "likely_fake",
  "campaign_count": 1,
  "discovery_sources": ["github_search_recent", "reddit_osinttools"],
  "event_sample_complete": false,
  "scan_date": "2026-05-17",
  "detection_rule": "co_starring"
}
```

**Query examples:**

```bash
# All likely_fake accounts from today
jq 'select(.scan_date == "2026-05-17" and .classification == "likely_fake") | .login' data/suspects.jsonl

# Accounts created in the last 3 days that were flagged
jq 'select(.account_created_at >= "2026-05-14") | [.login, .account_created_at, .classification] | @tsv' -r data/suspects.jsonl

# Which repos were targeted today, sorted by fakeness ratio
jq 'select(.scan_date == "2026-05-17") | [.full_name, .fakeness_ratio, .likely_fake] | @tsv' -r data/repos.jsonl | sort -t$'\''\t'\'' -k2 -rn

# Repos with the highest recycled-bot share from previously seen likely_fake accounts
jq 'select(.scan_date == "2026-05-17") | [.full_name, .known_likely_fake_ratio, .repeat_offenders] | @tsv' -r data/repos.jsonl | sort -t$'\''\t'\'' -k2 -rn

# All members of a specific campaign
jq 'select((.campaign_ids["owner/repo-a"] // []) | index("c-a3f9b2e1")) | [.login, .account_created_at, .composite] | @tsv' -r data/suspects.jsonl

# Repos a specific account targeted
jq 'select(.login == "user98432") | .target_repos[]' data/suspects.jsonl

# High-confidence repos: fakeness ratio above 60%
jq 'select(.fakeness_ratio >= 0.6) | [.full_name, .fakeness_ratio, .campaign_count] | @tsv' -r data/repos.jsonl | sort -t$'\t' -k2 -rn
```

---

## Setup

### 1. Fork this repo

Your fork owns the data. Results are committed back to `data/suspects.jsonl` and `data/repos.jsonl` on your fork after every daily run.

### 2. Add a GitHub PAT secret

Create a **classic** Personal Access Token with scopes:
- `public_repo`: read public repo events and stargazers, create issues on public repos
- `read:user`: fetch user profiles via GraphQL

**Settings &rarr; Secrets and variables &rarr; Actions &rarr; New repository secret** &rarr; name it `GH_TOKEN`.

> If GH_TOKEN is missing or rejected, Actions uses its repository token for analysis only. External notifications require a valid PAT. Manual runs default to notifications off.

### 3. Enable Actions

**Actions &rarr; Enable GitHub Actions** on your fork. The workflow runs at **07:00 UK time daily** using the `Europe/London` clock:
- **06:00 UTC** during British Summer Time
- **07:00 UTC** during Greenwich Mean Time

No extra scheduling environment variable is required. GitHub Actions cron is UTC-only, so the workflow triggers at both UTC hours and only proceeds when the local London time is 07:00. Manual trigger available via **Actions &rarr; Daily Phantom Stars Scan &rarr; Run workflow**.

After each run, the formatted scan report is visible in **Actions &rarr; [run] &rarr; Summary**.

### 4. Run locally

```bash
git clone https://github.com/YOUR_USERNAME/phantomstars.git
cd phantomstars
python -m venv venv && source venv/bin/activate
pip install -e .
GH_TOKEN=ghp_your_token python -m phantomstars.main
```

For an ad hoc local run after setup:

```bash
GH_TOKEN=ghp_your_token python -m phantomstars.main
```

To scan one repository instead of the normal discovery set:

```bash
PHANTOMSTARS_TARGET_REPO=owner/repo GH_TOKEN=ghp_your_token python -m phantomstars.main
```

### One-off requests

Users can request a one-off repo check in two ways:

1. Open the `Repo Check Request` issue template and provide the target repo plus requested depth.
2. Use **Actions -> Daily Phantom Stars Scan -> Run workflow** and optionally set:
   - `target_repo`: `owner/repo`
   - `request_depth`: `recent` or `lifetime-request`

Current behavior:

- `recent`: runs the targeted recent-engagement scan immediately.
- `lifetime-request`: runs a targeted lifetime scan across historical stars and forks for that repo only.
- The daily scheduled scan remains unchanged and continues to use the recent-engagement method.

Guardrails for lifetime mode:

- only available for explicit one-off targeted requests
- capped by configured repository-size limits before the scan starts
- slower and more API-intensive than the daily scan

---

## Project structure

```
phantomstars/
├── .github/
│   ├── workflows/daily-scan.yml       # Runs daily at 07:00 Europe/London
│   └── ISSUE_TEMPLATE/false_positive.yml
├── src/phantomstars/
│   ├── config.py                      # All constants, no argparse, no env parsing
│   ├── models.py                      # Frozen dataclasses
│   ├── github_client.py               # REST + GraphQL, tenacity retries, rate-limit aware
│   ├── heuristics.py                  # Per-user composite scoring engine
│   ├── campaigns.py                   # Co-starring group detection
│   ├── storage.py                     # JSONL append + query helpers
│   ├── reporter.py                    # README dashboard injector
│   ├── notifier.py                    # GitHub Issues notifier (files on targeted repos)
│   └── main.py                        # Orchestration entry point
├── tests/
│   ├── conftest.py
│   ├── test_heuristics.py
│   └── test_campaigns.py
├── data/
│   ├── suspects.jsonl                 # Append-only account findings ledger
│   ├── repos.jsonl                    # Append-only per-repo intelligence
│   └── allowlist.txt                  # Accounts excluded from future scans
└── pyproject.toml
```

---

## Limitations and known failure modes

- **Events API cap:** maximum 300 recent events per repo. Repos with thousands of stars in a day have partial coverage.
- **Coverage flag:** repos that hit the raw 300-event cap or become unavailable are marked as `incomplete` in reports and dashboards; ratios on those repos are conservative samples, not full-day counts.
- **Search index lag:** GitHub's search index is eventually consistent. Repos created seconds before the scan boundary may be missed.
- **Heuristic drift:** Bot operators adapt. Score weights may require periodic tuning; adjust constants in `config.py`.
- **First-time campaigns:** A group is only visible once its accounts have hit several scanned repos, so brand-new or single-use accounts are missed.
- **Fake stars do not identify the buyer:** Fake accounts also star unrelated projects.
- **Deleted issues:** If a maintainer deletes the issue instead of closing it, the bot cannot see that it reported the repo before.
- **Campaign ID drift:** If a bot farm's membership changes between scans (bots suspended, new bots added), the campaign ID changes. This reflects actual campaign evolution, not a bug.
- **Rate limits:** 5,000 API requests/hour on an authenticated PAT. Well within limits for standard trending page sizes.
- **Issues disabled:** Some targeted repos disable issues. Notifications for those repos are skipped silently.

---

## False positive process

If your account appears in `data/suspects.jsonl` and you believe it is incorrectly classified:

1. Find your entry: `jq 'select(.login == "YOUR_LOGIN")' data/suspects.jsonl`
2. [Open a false positive issue](../../issues/new?template=false_positive.yml) with your login, classification, scan date, and explanation
3. Reports are reviewed manually. Verified false positives are added to `data/allowlist.txt` and excluded from all future scans, repo ratios, and issue notifications.

Note: opening an issue does not modify or remove any existing data. The suspects ledger is append-only. The allowlist only affects future scans.

---

## Contributing

```bash
pip install -e ".[dev]"
python -m black .
python -m ruff check .
python -m mypy src
python -m pytest
```

All four must pass before a PR.

---

## Disclaimer

This tool performs read-only analysis of public GitHub data using the official GitHub API. Where issues are filed on targeted repositories, they contain probabilistic findings and are clearly labelled as automated. Findings are indicators, not accusations. False positives exist and are expected.

Built with AI as a coding partner, in response to an ecosystem problem created in part by AI.

---

## License

Apache 2.0. See [LICENSE](LICENSE)

---

## Author

Built by **tg12** &middot; [GitHub](https://github.com/tg12)

A **[JS Labs](https://labs.jamessawyer.co.uk/)** project &middot; [AI Slop Intelligence Dashboards](https://labs.jamessawyer.co.uk/ai-slop-intelligence-dashboards/)
