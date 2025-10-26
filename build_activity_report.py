#!/usr/bin/env python3
"""
Build a polished activity report from CSVs created by github_activity_report_v2.py.

Inputs (expected in ./out):
  - commits_by_repo.csv
  - prs_by_repo.csv
  - reviews_by_repo.csv
  - pull_requests.csv
  - reviews.csv
  - summary.md

Outputs (in ./out-report):
  - charts/*.png
  - activity_report.html  (self-contained HTML referencing charts/*.png)
  - activity_dashboard.xlsx (all raw sheets + Summary tab)

Usage:
  python3 build_activity_report.py --in out --out out-report
"""

import os
import argparse
import math
from datetime import datetime
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

def ensure_dir(p):
    os.makedirs(p, exist_ok=True)

def load_csv(path, required=True):
    if not os.path.exists(path):
        if required:
            raise FileNotFoundError(f"Missing required CSV: {path}")
        return pd.DataFrame()
    return pd.read_csv(path)

def weekly_counts(df, date_col):
    if df.empty:
        return pd.DataFrame(columns=["week", "count"])
    # normalize parses and resample by week
    t = df.copy()
    t[date_col] = pd.to_datetime(t[date_col], errors="coerce")
    t = t.dropna(subset=[date_col])
    if t.empty:
        return pd.DataFrame(columns=["week", "count"])
    t["week"] = t[date_col].dt.to_period("W").apply(lambda r: r.start_time.date())
    grp = t.groupby("week").size().reset_index(name="count").sort_values("week")
    return grp

def topn(df, col_repo="repository", col_count="count", n=10):
    if df.empty:
        return pd.DataFrame(columns=[col_repo, col_count])
    return df.groupby(col_repo)[col_count].sum().reset_index().sort_values(col_count, ascending=False).head(n)

def bar_chart(df, x, y, title, out_png):
    if df.empty:
        return
    plt.figure(figsize=(10, 5))
    plt.bar(df[x], df[y])
    plt.xticks(rotation=30, ha="right")
    plt.title(title)
    plt.tight_layout()
    plt.savefig(out_png, dpi=150)
    plt.close()

def line_chart(df, x, y, title, out_png):
    if df.empty:
        return
    plt.figure(figsize=(10, 5))
    plt.plot(df[x], df[y], marker="o")
    plt.xticks(rotation=30, ha="right")
    plt.title(title)
    plt.tight_layout()
    plt.savefig(out_png, dpi=150)
    plt.close()

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="inp", default="out", help="Input folder with CSVs")
    ap.add_argument("--out", dest="outp", default="out-report", help="Output folder for report")
    args = ap.parse_args()

    ensure_dir(args.outp)
    charts_dir = os.path.join(args.outp, "charts")
    ensure_dir(charts_dir)

    # Load CSVs
    commits_by_repo = load_csv(os.path.join(args.inp, "commits_by_repo.csv"), required=False)
    prs_by_repo     = load_csv(os.path.join(args.inp, "prs_by_repo.csv"), required=False)
    reviews_by_repo = load_csv(os.path.join(args.inp, "reviews_by_repo.csv"), required=False)
    pull_requests   = load_csv(os.path.join(args.inp, "pull_requests.csv"), required=False)
    reviews         = load_csv(os.path.join(args.inp, "reviews.csv"), required=False)

    # Summary stats
    total_commits = int(commits_by_repo["count"].sum()) if not commits_by_repo.empty else 0
    total_prs     = int(prs_by_repo["count"].sum()) if not prs_by_repo.empty else 0
    total_reviews = int(reviews_by_repo["count"].sum()) if not reviews_by_repo.empty else 0

    # Weekly trends
    prs_weekly = weekly_counts(pull_requests, "occurredAt")
    rvs_weekly = weekly_counts(reviews, "occurredAt")

    # Top repos
    top_pr_repos = topn(prs_by_repo, "repository", "count", 10)
    top_rv_repos = topn(reviews_by_repo, "repository", "count", 10)
    top_cm_repos = topn(commits_by_repo, "repository", "count", 10)

    # Charts
    pr_week_png = os.path.join(charts_dir, "prs_per_week.png")
    rv_week_png = os.path.join(charts_dir, "reviews_per_week.png")
    pr_top_png  = os.path.join(charts_dir, "top_repos_prs.png")
    rv_top_png  = os.path.join(charts_dir, "top_repos_reviews.png")
    cm_top_png  = os.path.join(charts_dir, "top_repos_commits.png")

    line_chart(prs_weekly, "week", "count", "Pull Requests per Week", pr_week_png)
    line_chart(rvs_weekly, "week", "count", "Reviews per Week", rv_week_png)
    bar_chart(top_pr_repos, "repository", "count", "Top Repositories by PRs", pr_top_png)
    bar_chart(top_rv_repos, "repository", "count", "Top Repositories by Reviews", rv_top_png)
    bar_chart(top_cm_repos, "repository", "count", "Top Repositories by Commits", cm_top_png)

    # HTML report
    html_path = os.path.join(args.outp, "activity_report.html")
    today = datetime.now().strftime("%Y-%m-%d")
    def img_tag(p): 
        return f'<img src="charts/{os.path.basename(p)}" alt="{os.path.basename(p)}" style="max-width:100%;height:auto;">' if os.path.exists(p) else "<p><em>No data for this chart.</em></p>"

    html = f"""<!doctype html>
<html>
<head>
  <meta charset="utf-8">
  <title>GitHub Activity Report</title>
  <style>
    body {{ font-family: system-ui, -apple-system, Segoe UI, Roboto, Helvetica, Arial, sans-serif; margin: 24px; }}
    h1,h2 {{ margin: 0 0 8px 0; }}
    .card {{ border:1px solid #e5e7eb; border-radius:12px; padding:16px; margin:16px 0; box-shadow:0 1px 2px rgba(0,0,0,0.04); }}
    .grid {{ display:grid; grid-template-columns: repeat(auto-fit,minmax(320px,1fr)); gap:16px; }}
    .metric {{ font-size: 28px; font-weight:600; }}
    .muted {{ color:#6b7280; font-size: 13px; }}
    table {{ border-collapse: collapse; width: 100%; }}
    th, td {{ text-align: left; padding: 8px; border-bottom: 1px solid #eee; }}
    th {{ background: #f8fafc; }}
  </style>
</head>
<body>
  <h1>GitHub Activity Report</h1>
  <p class="muted">Generated {today}</p>

  <div class="grid">
    <div class="card"><div class="metric">{total_commits}</div><div class="muted">Commits (sum across repos)</div></div>
    <div class="card"><div class="metric">{total_prs}</div><div class="muted">Pull Requests created</div></div>
    <div class="card"><div class="metric">{total_reviews}</div><div class="muted">Pull Request reviews</div></div>
  </div>

  <div class="card">
    <h2>Weekly Trends</h2>
    <div class="grid">
      <div>{img_tag(pr_week_png)}</div>
      <div>{img_tag(rv_week_png)}</div>
    </div>
  </div>

  <div class="card">
    <h2>Top Repositories</h2>
    <div class="grid">
      <div>
        <h3>By Pull Requests</h3>
        {img_tag(pr_top_png)}
      </div>
      <div>
        <h3>By Reviews</h3>
        {img_tag(rv_top_png)}
      </div>
      <div>
        <h3>By Commits</h3>
        {img_tag(cm_top_png)}
      </div>
    </div>
  </div>

  <div class="card">
    <h2>How to Export to PDF</h2>
    <p>Open this HTML in your browser and use <strong>Print → Save as PDF</strong> for a clean PDF snapshot.</p>
  </div>
</body>
</html>
"""
    with open(html_path, "w", encoding="utf-8") as f:
        f.write(html)

    # Excel dashboard
    xlsx_path = os.path.join(args.outp, "activity_dashboard.xlsx")
    with pd.ExcelWriter(xlsx_path, engine="xlsxwriter") as writer:
        if not commits_by_repo.empty: commits_by_repo.to_excel(writer, sheet_name="commits_by_repo", index=False)
        if not prs_by_repo.empty:     prs_by_repo.to_excel(writer, sheet_name="prs_by_repo", index=False)
        if not reviews_by_repo.empty: reviews_by_repo.to_excel(writer, sheet_name="reviews_by_repo", index=False)
        if not pull_requests.empty:   pull_requests.to_excel(writer, sheet_name="pull_requests", index=False)
        if not reviews.empty:         reviews.to_excel(writer, sheet_name="reviews", index=False)

        # Summary sheet
        import numpy as np
        summary_df = pd.DataFrame({
            "Metric": ["Commits (sum across repos)", "Pull Requests created", "Pull Request reviews"],
            "Value": [total_commits, total_prs, total_reviews]
        })
        summary_df.to_excel(writer, sheet_name="Summary", index=False)

    print("Report built at:", html_path)
    print("Excel dashboard:", xlsx_path)

if __name__ == "__main__":
    main()
