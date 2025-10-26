#!/usr/bin/env python3
"""
GitHub Activity Report (PRs, Reviews, Commits) using GraphQL API v4.

Usage:
  export GITHUB_TOKEN=<your_pat>
  python github_activity_report.py --user tapickell --from 2025-07-01 --to 2025-09-29
  # optional: filter to a single org (prefix match): --org-filter myorg
  # outputs: CSVs + summary.md in ./out/

Token scopes recommended (fine-grained or classic):
- repo (for private repos; at minimum: repo:status, repo:read)
- read:org (to access org repo names)
- read:user (profile info)

Notes:
- The GraphQL endpoint returns contributions visible to the token.
- Dates are ISO 8601 (YYYY-MM-DD). 'to' is exclusive per GitHub docs, so we add 1 day.
"""

import os
import sys
import csv
import json
import time
import argparse
import datetime as dt
from typing import Dict, Any, List, Optional

import requests
import pandas as pd

GITHUB_API = "https://api.github.com/graphql"

def iso_day_after(date_str: str) -> str:
    d = dt.date.fromisoformat(date_str)
    return (d + dt.timedelta(days=1)).isoformat()

def gh_post(token: str, query: str, variables: Dict[str, Any]) -> Dict[str, Any]:
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json"
    }
    resp = requests.post(GITHUB_API, json={"query": query, "variables": variables}, headers=headers, timeout=60)
    if resp.status_code != 200:
        raise RuntimeError(f"GitHub API error: {resp.status_code} {resp.text}")
    data = resp.json()
    if "errors" in data:
        raise RuntimeError(f"GitHub GraphQL errors: {data['errors']}")
    return data["data"]

# GraphQL queries
CONTRIBS_QUERY = """
query($login: String!, $from: DateTime!, $to: DateTime!) {
  user(login: $login) {
    login
    contributionsCollection(from: $from, to: $to) {
      restrictedContributionsCount
      contributionCalendar { totalContributions }
      commitContributionsByRepository(maxRepositories: 100) {
        repository { nameWithOwner isPrivate }
        contributions {
          totalCount
        }
      }
      pullRequestContributionsByRepository(maxRepositories: 100) {
        repository { nameWithOwner isPrivate }
        contributions {
          totalCount
        }
      }
      pullRequestReviewContributionsByRepository(maxRepositories: 100) {
        repository { nameWithOwner isPrivate }
        contributions {
          totalCount
        }
      }
    }
  }
}
"""

PRS_QUERY = """
query($login: String!, $from: DateTime!, $to: DateTime!, $after: String) {
  user(login: $login) {
    contributionsCollection(from: $from, to: $to) {
      pullRequestContributions(first: 50, after: $after) {
        pageInfo { hasNextPage endCursor }
        totalCount
        nodes {
          occurredAt
          pullRequest {
            number
            title
            url
            createdAt
            merged
            mergedAt
            state
            additions
            deletions
            changedFiles
            repository { nameWithOwner isPrivate }
          }
        }
      }
    }
  }
}
"""

REVIEWS_QUERY = """
query($login: String!, $from: DateTime!, $to: DateTime!, $after: String) {
  user(login: $login) {
    contributionsCollection(from: $from, to: $to) {
      pullRequestReviewContributions(first: 50, after: $after) {
        pageInfo { hasNextPage endCursor }
        totalCount
        nodes {
          occurredAt
          pullRequestReview {
            state
            submittedAt
            url
            pullRequest {
              number
              title
              url
              repository { nameWithOwner isPrivate }
            }
          }
        }
      }
    }
  }
}
"""

def paginate_contribs(token: str, login: str, from_iso: str, to_iso: str, query: str, root_path: List[str]) -> List[dict]:
    results = []
    after = None
    while True:
        vars = {"login": login, "from": from_iso, "to": to_iso, "after": after}
        data = gh_post(token, query, vars)
        cur = data
        for key in root_path:
            cur = cur[key]
        nodes = cur.get("nodes", [])
        results.extend(nodes)
        page_info = cur.get("pageInfo", {})
        if not page_info.get("hasNextPage"):
            break
        after = page_info.get("endCursor")
        time.sleep(0.2)
    return results

def main():
    parser = argparse.ArgumentParser(description="GitHub activity report (PRs, Reviews, Commits) via GraphQL")
    parser.add_argument("--user", required=True, help="GitHub username to report on")
    parser.add_argument("--from", dest="date_from", required=True, help="Start date (YYYY-MM-DD) inclusive")
    parser.add_argument("--to", dest="date_to", required=True, help="End date (YYYY-MM-DD) inclusive")
    parser.add_argument("--org-filter", help="Only include repos where nameWithOwner starts with this org (e.g., myorg/)")
    parser.add_argument("--out", default="out", help="Output directory (default: ./out)")
    args = parser.parse_args()

    token = os.environ.get("GITHUB_TOKEN")
    if not token:
        print("ERROR: GITHUB_TOKEN environment variable not set.", file=sys.stderr)
        sys.exit(1)

    to_exclusive = iso_day_after(args.date_to)
    os.makedirs(args.out, exist_ok=True)

    data = gh_post(token, CONTRIBS_QUERY, {"login": args.user, "from": args.date_from, "to": to_exclusive})
    cc = data["user"]["contributionsCollection"]

    def to_rows(key):
        rows = []
        for item in cc.get(key, []):
            repo = item["repository"]["nameWithOwner"]
            if args.org_filter and not repo.startswith(args.org_filter + "/"):
                continue
            rows.append({
                "repository": repo,
                "is_private": item["repository"]["isPrivate"],
                "count": item["contributions"]["totalCount"]
            })
        return rows

    commits_by_repo = to_rows("commitContributionsByRepository")
    prs_by_repo = to_rows("pullRequestContributionsByRepository")
    reviews_by_repo = to_rows("pullRequestReviewContributionsByRepository")

    pr_nodes = paginate_contribs(
        token, args.user, args.date_from, to_exclusive, PRS_QUERY,
        ["user", "contributionsCollection", "pullRequestContributions"]
    )
    pr_rows = []
    for n in pr_nodes:
        pr = n["pullRequest"]
        repo = pr["repository"]["nameWithOwner"]
        if args.org_filter and not repo.startswith(args.org_filter + "/"):
            continue
        pr_rows.append({
            "occurredAt": n["occurredAt"],
            "repository": repo,
            "number": pr["number"],
            "title": pr["title"],
            "url": pr["url"],
            "createdAt": pr["createdAt"],
            "state": pr["state"],
            "merged": pr["merged"],
            "mergedAt": pr["mergedAt"],
            "additions": pr["additions"],
            "deletions": pr["deletions"],
            "changedFiles": pr["changedFiles"]
        })

    review_nodes = paginate_contribs(
        token, args.user, args.date_from, to_exclusive, REVIEWS_QUERY,
        ["user", "contributionsCollection", "pullRequestReviewContributions"]
    )
    review_rows = []
    for n in review_nodes:
        rv = n["pullRequestReview"]
        pr = rv["pullRequest"]
        repo = pr["repository"]["nameWithOwner"]
        if args.org_filter and not repo.startswith(args.org_filter + "/"):
            continue
        review_rows.append({
            "occurredAt": n["occurredAt"],
            "repository": repo,
            "state": rv["state"],
            "submittedAt": rv["submittedAt"],
            "reviewUrl": rv["url"],
            "pullRequestNumber": pr["number"],
            "pullRequestTitle": pr["title"],
            "pullRequestUrl": pr["url"]
        })

    def write_csv(name, rows, columns=None):
        path = os.path.join(args.out, name)
        df = pd.DataFrame(rows)
        if columns:
            for col in columns:
                if col not in df.columns:
                    df[col] = None
            df = df[columns]
        df.to_csv(path, index=False)
        return path

    commits_csv = write_csv("commits_by_repo.csv", commits_by_repo, ["repository","is_private","count"])
    prs_csv = write_csv("pull_requests.csv", pr_rows, [
        "occurredAt","repository","number","title","url","createdAt","state","merged","mergedAt","additions","deletions","changedFiles"
    ])
    reviews_csv = write_csv("reviews.csv", review_rows, [
        "occurredAt","repository","state","submittedAt","reviewUrl","pullRequestNumber","pullRequestTitle","pullRequestUrl"
    ])
    reviews_by_repo_csv = write_csv("reviews_by_repo.csv", reviews_by_repo, ["repository","is_private","count"])
    prs_by_repo_csv = write_csv("prs_by_repo.csv", prs_by_repo, ["repository","is_private","count"])

    total_commits = sum(r["count"] for r in commits_by_repo)
    total_prs = sum(r["count"] for r in prs_by_repo)
    total_reviews = sum(r["count"] for r in reviews_by_repo)
    total_contribs = cc["contributionCalendar"]["totalContributions"]

    summary = f"""# GitHub Activity Summary
**User:** {data['user']['login']}
**Range:** {args.date_from} → {args.date_to}

- **Total contributions (calendar):** {total_contribs}
- **Commits (sum across repos):** {total_commits}
- **Pull Requests created:** {total_prs}
- **Pull Request Reviews:** {total_reviews}

## By Repository (Counts)
### Commits
{json.dumps(commits_by_repo, indent=2)}

### Pull Requests
{json.dumps(prs_by_repo, indent=2)}

### Reviews
{json.dumps(reviews_by_repo, indent=2)}

## Files Generated
- {os.path.abspath(commits_csv)}
- {os.path.abspath(prs_csv)}
- {os.path.abspath(reviews_csv)}
- {os.path.abspath(prs_by_repo_csv)}
- {os.path.abspath(reviews_by_repo_csv)}
"""
    out_dir = os.path.abspath(args.out)
    with open(os.path.join(out_dir, "summary.md"), "w", encoding="utf-8") as f:
        f.write(summary)

    print("Done! See output directory:", out_dir)

if __name__ == "__main__":
    main()
