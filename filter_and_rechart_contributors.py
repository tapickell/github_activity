#!/usr/bin/env python3
"""
Filter contributors from comparison CSVs and regenerate charts.

Rules:
- Exclude a given list of usernames (case-insensitive).
- Exclude any contributor whose totals have a zero in ANY of the three columns
  (total_prs == 0 OR total_reviews == 0 OR total_commits == 0).
  This ensures the leaderboard contains consistently engaged contributors.
- For the per-repo file, we keep only rows for contributors that survive the totals filter.

Inputs (in --in):
  - contributors_summary.csv or contributors_summary_filtered.csv
  - contributors_by_repo.csv or contributors_by_repo_filtered.csv

Outputs (in --out):
  - contributors_summary_filtered.csv
  - contributors_by_repo_filtered.csv
  - charts/leaderboard_prs_filtered.png
  - charts/leaderboard_reviews_filtered.png
  - charts/leaderboard_commits_filtered.png

Usage:
  python3 filter_and_rechart_contributors.py --in out-compare-hatch --out out-compare-hatch --exclude cursor greptile-apps thiagogsr APB9785 msramos dependabot
"""

import os
import argparse
import pandas as pd

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

def load_csv(path, required=True):
    if not os.path.exists(path):
        if required:
            raise FileNotFoundError(f"Missing required CSV: {path}")
        return pd.DataFrame()
    return pd.read_csv(path)

def save_leaderboard_chart(df, value_col, title, out_png, topn=15):
    if df.empty or value_col not in df.columns:
        return
    d = df.nlargest(topn, value_col)[["login", value_col]].iloc[::-1]
    plt.figure(figsize=(10, max(4, len(d)*0.4)))
    plt.barh(d["login"], d[value_col])
    plt.title(title)
    plt.tight_layout()
    plt.savefig(out_png, dpi=150)
    plt.close()

def main():
    ap = argparse.ArgumentParser(description="Filter contributors and regenerate charts")
    ap.add_argument("--in", dest="inp", required=True, help="Input folder containing contributors_*.csv")
    ap.add_argument("--out", dest="outp", required=True, help="Output folder (can be same as input)")
    ap.add_argument("--exclude", nargs="*", default=[], help="Usernames to exclude (case-insensitive)")
    args = ap.parse_args()

    exclude_set = {u.lower() for u in args.exclude}

    os.makedirs(args.outp, exist_ok=True)
    charts_dir = os.path.join(args.outp, "charts")
    os.makedirs(charts_dir, exist_ok=True)

    # Prefer filtered inputs if they already exist, else use base files
    sum_path_candidates = ["contributors_summary_filtered.csv", "contributors_summary.csv"]
    by_repo_candidates = ["contributors_by_repo_filtered.csv", "contributors_by_repo.csv"]

    def pick_first_existing(cands):
        for nm in cands:
            p = os.path.join(args.inp, nm)
            if os.path.exists(p):
                return p
        # fallback to first (will raise later if missing)
        return os.path.join(args.inp, cands[0])

    summary_path = pick_first_existing(sum_path_candidates)
    by_repo_path = pick_first_existing(by_repo_candidates)

    df_sum = load_csv(summary_path, required=True)
    df_repo = load_csv(by_repo_path, required=True)

    # Normalize login column and filter username exclusions
    if "login" not in df_sum.columns:
        raise ValueError("Summary CSV must include a 'login' column.")
    if "login" not in df_repo.columns:
        raise ValueError("By-repo CSV must include a 'login' column.")

    df_sum["login_norm"] = df_sum["login"].astype(str).str.lower()
    df_repo["login_norm"] = df_repo["login"].astype(str).str.lower()

    df_sum_f = df_sum[~df_sum["login_norm"].isin(exclude_set)].copy()

    # Drop users with any zero in totals (require all three columns exist; if not, treat missing as zero)
    for col in ["total_prs", "total_reviews", "total_commits"]:
        if col not in df_sum_f.columns:
            df_sum_f[col] = 0
    df_sum_f = df_sum_f[(df_sum_f["total_prs"] > 0) & (df_sum_f["total_reviews"] > 0) & (df_sum_f["total_commits"] > 0)]

    # Keep only rows in by-repo for contributors that survived the totals filter
    keep_logins = set(df_sum_f["login"].astype(str))
    df_repo_f = df_repo[df_repo["login"].astype(str).isin(keep_logins)].copy()

    # Drop helper column
    df_sum_f = df_sum_f.drop(columns=["login_norm"], errors="ignore")
    df_repo_f = df_repo_f.drop(columns=["login_norm"], errors="ignore")

    # Sort filtered summary for nicer charts
    sort_cols = [c for c in ["total_prs","total_reviews","total_commits"] if c in df_sum_f.columns]
    if sort_cols:
        df_sum_f = df_sum_f.sort_values(sort_cols, ascending=False)

    # Save filtered CSVs
    out_summary = os.path.join(args.outp, "contributors_summary_filtered.csv")
    out_by_repo = os.path.join(args.outp, "contributors_by_repo_filtered.csv")
    df_sum_f.to_csv(out_summary, index=False)
    df_repo_f.to_csv(out_by_repo, index=False)

    # Charts
    if "total_prs" in df_sum_f.columns:
        save_leaderboard_chart(df_sum_f, "total_prs", "Top Contributors by PRs",
                               os.path.join(charts_dir, "leaderboard_prs_filtered.png"))
    if "total_reviews" in df_sum_f.columns:
        save_leaderboard_chart(df_sum_f, "total_reviews", "Top Contributors by Reviews",
                               os.path.join(charts_dir, "leaderboard_reviews_filtered.png"))
    if "total_commits" in df_sum_f.columns:
        save_leaderboard_chart(df_sum_f, "total_commits", "Top Contributors by Commits",
                               os.path.join(charts_dir, "leaderboard_commits_filtered.png"))

    print("Wrote:")
    print(" -", out_summary)
    print(" -", out_by_repo)
    print(" - charts/*_filtered.png")

if __name__ == "__main__":
    main()
