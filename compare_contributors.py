#!/usr/bin/env python3
"""
Compare a user's GitHub activity (PRs, Reviews, Commits) to other contributors
across the same repositories within a date range.

Quick start:
  export GITHUB_TOKEN=YOUR_TOKEN
  # If you've already run github_activity_report_v2.py, it will auto-discover repos from ./out/*.csv
  python3 compare_contributors.py --user tapickell --from 2025-02-01 --to 2025-09-29 --in out --out out-compare
  # Or explicitly pass a list of repos (owner/name):
  python3 compare_contributors.py --user tapickell --from 2025-02-01 --to 2025-09-29 --repos owner1/repoA owner2/repoB

Outputs (in --out):
  - contributors_summary.csv        (login, total_prs, total_reviews, total_commits)
  - contributors_by_repo.csv        (repository, login, prs, reviews, commits)
  - charts/leaderboard_prs.png      (top contributors by PRs)
  - charts/leaderboard_reviews.png  (top contributors by Reviews)
  - charts/leaderboard_commits.png  (top contributors by Commits)
"""

import os
import sys
import time
import argparse
import datetime as dt
from typing import Dict, Any, List, Tuple, Optional, DefaultDict
from collections import defaultdict, Counter

import requests
import pandas as pd

# Optional: charts
try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    HAVE_PLOTS = True
except Exception:
    HAVE_PLOTS = False

GQL_ENDPOINT = "https://api.github.com/graphql"
REST_API = "https://api.github.com"

def to_date_range_for_search(date_from: str, date_to: str) -> str:
    # GitHub search uses YYYY-MM-DD..YYYY-MM-DD (inclusive)
    return f"{date_from}..{date_to}"

def gh_graphql(token: str, query: str, variables: Dict[str, Any]) -> Dict[str, Any]:
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}
    r = requests.post(GQL_ENDPOINT, json={"query": query, "variables": variables}, headers=headers, timeout=60)
    if r.status_code != 200:
        raise RuntimeError(f"GraphQL HTTP {r.status_code}: {r.text}")
    data = r.json()
    if "errors" in data:
        raise RuntimeError(f"GraphQL Errors: {data['errors']}")
    return data["data"]

def rest_get(token: str, url: str, params: Dict[str, Any] = None) -> requests.Response:
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}
    r = requests.get(url, headers=headers, params=params, timeout=60)
    return r

# --- GraphQL Queries ---

# Search PRs in a repo within a created: date range. We'll page through results.
SEARCH_PRS_QUERY = """
query($q: String!, $after: String) {
  search(type: ISSUE, query: $q, first: 50, after: $after) {
    issueCount
    pageInfo { hasNextPage endCursor }
    nodes {
      ... on PullRequest {
        number
        title
        url
        createdAt
        author { login }
        repository { nameWithOwner }
      }
    }
  }
}
"""

# For a specific PR, page through reviews to count authors.
PR_REVIEWS_QUERY = """
query($owner: String!, $name: String!, $number: Int!, $after: String) {
  repository(owner: $owner, name: $name) {
    pullRequest(number: $number) {
      reviews(first: 50, after: $after) {
        pageInfo { hasNextPage endCursor }
        nodes {
          author { login }
          submittedAt
          state
          url
        }
      }
    }
  }
}
"""

def paginate_search_prs(token: str, repo_full: str, date_from: str, date_to: str) -> List[Dict[str, Any]]:
    # Build GitHub search query: repo:owner/name is:pr created:YYYY-MM-DD..YYYY-MM-DD
    created_range = to_date_range_for_search(date_from, date_to)
    q = f'repo:{repo_full} is:pr created:{created_range}'
    results = []
    after = None
    while True:
        data = gh_graphql(token, SEARCH_PRS_QUERY, {"q": q, "after": after})
        s = data["search"]
        for node in s["nodes"]:
            if node is not None:
                results.append(node)
        if not s["pageInfo"]["hasNextPage"]:
            break
        after = s["pageInfo"]["endCursor"]
        time.sleep(0.2)
    return results

def paginate_pr_reviews(token: str, owner: str, name: str, number: int) -> List[Dict[str, Any]]:
    reviews = []
    after = None
    while True:
        data = gh_graphql(token, PR_REVIEWS_QUERY, {"owner": owner, "name": name, "number": number, "after": after})
        pr = data["repository"]["pullRequest"]
        if pr is None:
            break
        rv = pr["reviews"]
        for node in rv["nodes"]:
            if node is not None:
                reviews.append(node)
        if not rv["pageInfo"]["hasNextPage"]:
            break
        after = rv["pageInfo"]["endCursor"]
        time.sleep(0.2)
    return reviews

def load_repos_from_csvs(inp_dir: str) -> List[str]:
    repo_sets = set()
    for fname in ["prs_by_repo.csv", "reviews_by_repo.csv", "commits_by_repo.csv"]:
        path = os.path.join(inp_dir, fname)
        if os.path.exists(path):
            try:
                df = pd.read_csv(path)
                if "repository" in df.columns:
                    repo_sets.update(df["repository"].dropna().tolist())
            except Exception:
                pass
    return sorted(repo_sets)

def parse_owner_name(repo_full: str) -> Tuple[str, str]:
    owner, name = repo_full.split("/", 1)
    return owner, name

def try_fetch_commits_by_contributor(token: str, owner: str, name: str, start_date: str, end_date: str) -> Dict[str, int]:
    """Best-effort via REST /repos/{owner}/{repo}/stats/contributors (last 52 weeks weekly buckets)."""
    url = f"{REST_API}/repos/{owner}/{name}/stats/contributors"
    r = rest_get(token, url)
    if r.status_code == 202:
        # GitHub is computing stats; ask the caller to retry later.
        return {}
    if r.status_code != 200:
        return {}
    arr = r.json() or []
    # Sum weeks within our date range per author.login
    start_dt = dt.datetime.fromisoformat(start_date + "T00:00:00")
    end_dt = dt.datetime.fromisoformat(end_date + "T23:59:59")
    out: Dict[str, int] = defaultdict(int)
    for entry in arr:
        author = entry.get("author") or {}
        login = author.get("login") or "unknown"
        for wk in entry.get("weeks", []):
            # wk: {w: unix_ts, a:additions, d:deletions, c:commits}
            w_ts = wk.get("w")
            if w_ts is None: 
                continue
            w_dt = dt.datetime.utcfromtimestamp(int(w_ts))
            if start_dt <= w_dt <= end_dt:
                out[login] += int(wk.get("c", 0))
    return dict(out)

def main():
    ap = argparse.ArgumentParser(description="Compare user vs other contributors across repos/time window.")
    ap.add_argument("--user", required=True, help="Your GitHub username (to highlight in results).")
    ap.add_argument("--from", dest="date_from", required=True, help="Start date YYYY-MM-DD (inclusive)")
    ap.add_argument("--to", dest="date_to", required=True, help="End date YYYY-MM-DD (inclusive)")
    ap.add_argument("--in", dest="inp", default="out", help="Folder to auto-discover repos from CSVs (prs_by_repo.csv, etc.)")
    ap.add_argument("--repos", nargs="*", help="Explicit list of repos owner/name (overrides --in discovery)")
    ap.add_argument("--out", dest="outp", default="out-compare", help="Output folder")
    args = ap.parse_args()

    token = os.environ.get("GITHUB_TOKEN")
    if not token:
        print("ERROR: GITHUB_TOKEN not set.", file=sys.stderr)
        sys.exit(1)

    os.makedirs(args.outp, exist_ok=True)
    charts_dir = os.path.join(args.outp, "charts")
    os.makedirs(charts_dir, exist_ok=True)

    # Determine repos
    if args.repos:
        repos = args.repos
    else:
        repos = load_repos_from_csvs(args.inp)
        if not repos:
            print("No repos discovered from input CSVs; pass --repos owner/name ...", file=sys.stderr)
            sys.exit(1)

    # Aggregate maps
    # per-repo -> login -> counts
    repo_login_counts: Dict[str, Dict[str, Dict[str, int]]] = {}
    # total across repos -> login -> totals
    totals: Dict[str, Dict[str, int]] = defaultdict(lambda: {"prs": 0, "reviews": 0, "commits": 0})

    for repo in repos:
        owner, name = parse_owner_name(repo)
        login_counts = defaultdict(lambda: {"prs": 0, "reviews": 0, "commits": 0})

        # 1) PRs via GraphQL search
        try:
            prs = paginate_search_prs(token, repo, args.date_from, args.date_to)
        except Exception as e:
            print(f"[WARN] Failed PR search for {repo}: {e}", file=sys.stderr)
            prs = []

        for pr in prs:
            author = (pr.get("author") or {}).get("login") or "unknown"
            login_counts[author]["prs"] += 1

        # 2) Reviews per PR via GraphQL (paginated)
        for pr in prs:
            number = pr.get("number")
            if number is None:
                continue
            try:
                revs = paginate_pr_reviews(token, owner, name, int(number))
            except Exception as e:
                print(f"[WARN] Failed reviews for {repo}#{number}: {e}", file=sys.stderr)
                continue
            for rv in revs:
                author = (rv.get("author") or {}).get("login") or "unknown"
                login_counts[author]["reviews"] += 1

        # 3) Commits per contributor via REST stats (best-effort)
        cm = try_fetch_commits_by_contributor(token, owner, name, args.date_from, args.date_to)
        for login, c in cm.items():
            login_counts[login]["commits"] += int(c)

        repo_login_counts[repo] = login_counts

        # Add into totals
        for login, counts in login_counts.items():
            totals[login]["prs"] += counts["prs"]
            totals[login]["reviews"] += counts["reviews"]
            totals[login]["commits"] += counts["commits"]

        # Be polite to the API
        time.sleep(0.3)

    # Dump CSVs
    rows_by_repo = []
    for repo, lmap in repo_login_counts.items():
        for login, counts in lmap.items():
            rows_by_repo.append({
                "repository": repo,
                "login": login,
                "prs": counts["prs"],
                "reviews": counts["reviews"],
                "commits": counts["commits"]
            })
    df_by_repo = pd.DataFrame(rows_by_repo)
    df_by_repo.to_csv(os.path.join(args.outp, "contributors_by_repo.csv"), index=False)

    rows_total = []
    for login, counts in totals.items():
        rows_total.append({
            "login": login,
            "total_prs": counts["prs"],
            "total_reviews": counts["reviews"],
            "total_commits": counts["commits"],
            "is_you": "yes" if login.lower() == args.user.lower() else "no"
        })
    df_total = pd.DataFrame(rows_total).sort_values(["total_prs","total_reviews","total_commits"], ascending=False)
    df_total.to_csv(os.path.join(args.outp, "contributors_summary.csv"), index=False)

    # Charts (optional)
    if HAVE_PLOTS:
        def leaderboard_chart(df, value_col, title, out_png, topn=15):
            if df.empty:
                return
            d = df.nlargest(topn, value_col)[["login", value_col]].iloc[::-1]  # reverse for horizontal
            plt.figure(figsize=(10, max(4, len(d)*0.4)))
            plt.barh(d["login"], d[value_col])
            plt.title(title)
            plt.tight_layout()
            plt.savefig(out_png, dpi=150)
            plt.close()

        leaderboard_chart(df_total, "total_prs", "Top Contributors by PRs", os.path.join(charts_dir, "leaderboard_prs.png"))
        leaderboard_chart(df_total, "total_reviews", "Top Contributors by Reviews", os.path.join(charts_dir, "leaderboard_reviews.png"))
        leaderboard_chart(df_total, "total_commits", "Top Contributors by Commits", os.path.join(charts_dir, "leaderboard_commits.png"))

    print("Done. Wrote:")
    print(" -", os.path.join(args.outp, "contributors_by_repo.csv"))
    print(" -", os.path.join(args.outp, "contributors_summary.csv"))
    if HAVE_PLOTS:
        print(" - charts/*.png")
    else:
        print("Note: matplotlib unavailable; charts were skipped.")
    
if __name__ == "__main__":
    main()
