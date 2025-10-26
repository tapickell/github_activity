#!/usr/bin/env python3
import argparse
import csv
import os
import sys
import time
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple
import requests

try:
    from dateutil import parser as dateparser
except Exception:
    dateparser = None

API = "https://api.github.com"

def debug(msg: str):
    sys.stderr.write(msg + "\n")

def parse_link_header(link_header: str) -> Dict[str, str]:
    links = {}
    if not link_header:
        return links
    parts = link_header.split(",")
    for part in parts:
        section = part.split(";")
        if len(section) < 2:
            continue
        url = section[0].strip()[1:-1]
        rel = section[1].strip().split("=")[1].strip('"')
        links[rel] = url
    return links

def gh_get(url: str, token: str, params: dict = None, timeout: int = 30, retries: int = 3) -> Tuple[dict, dict]:
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "org-pr-comments-collector"
    }
    attempt = 0
    last_exc = None
    while attempt < retries:
        try:
            r = requests.get(url, headers=headers, params=params or {}, timeout=timeout)
            if r.status_code == 403 and r.headers.get("X-RateLimit-Remaining") == "0":
                reset_ts = int(r.headers.get("X-RateLimit-Reset", "0"))
                sleep_for = max(0, reset_ts - int(time.time()) + 1)
                debug(f"[rate-limit] Sleeping {sleep_for}s until reset...")
                time.sleep(sleep_for)
                continue
            if r.status_code >= 400:
                if r.status_code in (502, 503, 504):
                    time.sleep(2 ** attempt)
                    attempt += 1
                    continue
                raise RuntimeError(f"GET {url} -> {r.status_code} {r.text}")
            try:
                data = r.json()
            except Exception:
                data = {}
            return data, r.headers
        except requests.RequestException as e:
            last_exc = e
            time.sleep(2 ** attempt)
            attempt += 1
    if last_exc:
        raise RuntimeError(f"GET {url} failed after {retries} retries: {last_exc}")
    return {}, {}

def gh_get_paginated(url: str, token: str, params: dict = None, timeout: int = 30):
    params = params.copy() if params else {}
    params.setdefault("per_page", 100)
    while True:
        data, headers = gh_get(url, token, params=params, timeout=timeout)
        if isinstance(data, list):
            for item in data:
                yield item
        else:
            items = data.get("items", [])
            for item in items:
                yield item
        links = parse_link_header(headers.get("Link", ""))
        if "next" in links:
            url = links["next"]
            params = None
        else:
            break

def list_org_repos(org: str, token: str, timeout: int = 30):
    url = f"{API}/orgs/{org}/repos"
    for repo in gh_get_paginated(url, token, params={"type": "all", "sort": "full_name"}, timeout=timeout):
        yield repo

def list_single_repo(full_name: str, token: str, timeout: int = 30):
    url = f"{API}/repos/{full_name}"
    data, _ = gh_get(url, token, timeout=timeout)
    if data and data.get("full_name") == full_name:
        yield data

def list_pull_request(pr_url: str, token: str, timeout: int = 30) -> dict:
    data, _ = gh_get(pr_url, token, timeout=timeout)
    return data

def list_issue(issue_url: str, token: str, timeout: int = 30) -> dict:
    data, _ = gh_get(issue_url, token, timeout=timeout)
    return data

def list_issue_comments(repo_full: str, token: str, since_iso: Optional[str] = None, timeout: int = 30):
    url = f"{API}/repos/{repo_full}/issues/comments"
    params = {}
    if since_iso:
        params["since"] = since_iso
    for c in gh_get_paginated(url, token, params=params, timeout=timeout):
        yield c

def list_review_comments(repo_full: str, token: str, since_iso: Optional[str] = None, timeout: int = 30):
    url = f"{API}/repos/{repo_full}/pulls/comments"
    params = {}
    if since_iso:
        params["since"] = since_iso
    for c in gh_get_paginated(url, token, params=params, timeout=timeout):
        yield c

def list_issue_comments_for_pr(repo_full: str, pr_number: int, token: str, timeout: int = 30):
    url = f"{API}/repos/{repo_full}/issues/{pr_number}/comments"
    for c in gh_get_paginated(url, token, timeout=timeout):
        yield c

def list_review_comments_for_pr(repo_full: str, pr_number: int, token: str, timeout: int = 30):
    url = f"{API}/repos/{repo_full}/pulls/{pr_number}/comments"
    for c in gh_get_paginated(url, token, timeout=timeout):
        yield c

def to_iso(dt_str: str) -> str:
    try:
        if dateparser:
            dt = dateparser.parse(dt_str)
        else:
            dt = datetime.fromisoformat(dt_str.replace("Z", "+00:00"))
        return dt.astimezone(timezone.utc).isoformat()
    except Exception:
        return dt_str

def collect_comments_for_repo(repo_full: str, user: str, token: str, w, since: Optional[str], timeout: int):
    debug(f"[repo] {repo_full}")
    issue_count = review_count = 0

    for c in list_issue_comments(repo_full, token, since_iso=since, timeout=timeout):
        if not c or c.get("user", {}).get("login", "").lower() != user.lower():
            continue
        issue_url = c.get("issue_url")
        issue = list_issue(issue_url, token, timeout=timeout) if issue_url else {}
        if not issue.get("pull_request"):
            continue
        pr_author = issue.get("user", {}).get("login", "")
        if pr_author and pr_author.lower() == user.lower():
            continue
        pr_number = issue.get("number")
        pr_title = issue.get("title", "")
        responses = []
        first_resp_at = ""
        first_resp_author = ""
        for oc in list_issue_comments_for_pr(repo_full, pr_number, token, timeout=timeout):
            if oc["id"] == c["id"]:
                continue
            if oc.get("created_at", "") > c.get("created_at", "") and oc.get("user", {}).get("login", "").lower() != user.lower():
                responses.append(oc.get("user", {}).get("login", ""))
                if not first_resp_at:
                    first_resp_at = oc.get("created_at", "")
                    first_resp_author = oc.get("user", {}).get("login", "")
        w.writerow({
            "repository": repo_full,
            "pr_number": pr_number,
            "pr_title": pr_title,
            "pr_author_login": pr_author,
            "comment_type": "issue",
            "comment_id": c.get("id"),
            "in_reply_to_id": "",
            "comment_url": c.get("html_url", ""),
            "created_at": to_iso(c.get("created_at", "")),
            "updated_at": to_iso(c.get("updated_at", "")),
            "author_login": c.get("user", {}).get("login", ""),
            "body": (c.get("body", "") or "").replace("\r\n", "\n"),
            "responses_count": len(responses),
            "responses_authors": ";".join(sorted(set(responses))),
            "first_response_at": to_iso(first_resp_at) if first_resp_at else "",
            "first_response_author": first_resp_author,
        })
        issue_count += 1

    for rc in list_review_comments(repo_full, token, since_iso=since, timeout=timeout):
        if not rc or rc.get("user", {}).get("login", "").lower() != user.lower():
            continue
        pr_url = rc.get("pull_request_url")
        pr = list_pull_request(pr_url, token, timeout=timeout) if pr_url else {}
        pr_author = pr.get("user", {}).get("login", "")
        if pr_author and pr_author.lower() == user.lower():
            continue
        pr_number = pr.get("number")
        pr_title = pr.get("title", "")
        responses = []
        first_resp_at = ""
        first_resp_author = ""
        for orc in list_review_comments_for_pr(repo_full, pr_number, token, timeout=timeout):
            if orc["id"] == rc["id"]:
                continue
            is_reply = orc.get("in_reply_to_id") == rc.get("id")
            later_comment = orc.get("created_at", "") > rc.get("created_at", "")
            other_author = orc.get("user", {}).get("login", "").lower() != user.lower()
            if other_author and (is_reply or later_comment):
                responses.append(orc.get("user", {}).get("login", ""))
                if not first_resp_at:
                    first_resp_at = orc.get("created_at", "")
                    first_resp_author = orc.get("user", {}).get("login", "")
        w.writerow({
            "repository": repo_full,
            "pr_number": pr_number,
            "pr_title": pr_title,
            "pr_author_login": pr_author,
            "comment_type": "review",
            "comment_id": rc.get("id"),
            "in_reply_to_id": rc.get("in_reply_to_id") or "",
            "comment_url": rc.get("html_url", ""),
            "created_at": to_iso(rc.get("created_at", "")),
            "updated_at": to_iso(rc.get("updated_at", "")),
            "author_login": rc.get("user", {}).get("login", ""),
            "body": (rc.get("body", "") or "").replace("\r\n", "\n"),
            "responses_count": len(responses),
            "responses_authors": ";".join(sorted(set(responses))),
            "first_response_at": to_iso(first_resp_at) if first_resp_at else "",
            "first_response_author": first_resp_author,
        })
        review_count += 1

    debug(f"[repo] {repo_full} -> wrote {issue_count} issue comments, {review_count} review comments")

def collect_comments(org: Optional[str], repo: Optional[str], user: str, token: str, out_csv: str, since: Optional[str] = None, timeout: int = 30):
    fieldnames = [
        "repository","pr_number","pr_title","pr_author_login",
        "comment_type","comment_id","in_reply_to_id","comment_url",
        "created_at","updated_at","author_login","body",
        "responses_count","responses_authors","first_response_at","first_response_author"
    ]

    os.makedirs(os.path.dirname(out_csv) or ".", exist_ok=True)
    with open(out_csv, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()

        if repo:
            for r in list_single_repo(repo, token, timeout=timeout):
                collect_comments_for_repo(r["full_name"], user, token, w, since, timeout)
        elif org:
            for r in list_org_repos(org, token, timeout=timeout):
                collect_comments_for_repo(r["full_name"], user, token, w, since, timeout)
        else:
            raise ValueError("Provide either --repo owner/name or --org orgname")

def main():
    ap = argparse.ArgumentParser(description="Collect all PR comments authored by a user (excluding their own PRs).")
    ap.add_argument("--org", help="Organization name, e.g., Hatch1fy")
    ap.add_argument("--repo", help="Single repository in 'owner/name' form; if provided, overrides --org")
    ap.add_argument("--user", required=True, help="GitHub login of the author to collect comments for")
    ap.add_argument("--out", required=True, help="Output CSV file path")
    ap.add_argument("--token", default=os.getenv("GITHUB_TOKEN"), help="GitHub token (or set GITHUB_TOKEN env var)")
    ap.add_argument("--since", help="Optional ISO date (e.g., 2024-01-01) to limit scanning")
    ap.add_argument("--timeout", type=int, default=30, help="Per-request timeout in seconds (default 30)")
    args = ap.parse_args()

    if not args.token:
        print("Error: Provide a GitHub token via --token or GITHUB_TOKEN env var.", file=sys.stderr)
        sys.exit(1)

    since_iso = None
    if args.since:
        try:
            dt = datetime.fromisoformat(args.since)
            since_iso = dt.isoformat()
        except Exception:
            if dateparser:
                dt = dateparser.parse(args.since)
                since_iso = dt.isoformat()
            else:
                print("Warning: --since not a valid ISO date and python-dateutil not installed. Ignoring.", file=sys.stderr)

    collect_comments(args.org, args.repo, args.user, args.token, args.out, since=since_iso, timeout=args.timeout)

if __name__ == "__main__":
    main()
