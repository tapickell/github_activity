#!/usr/bin/env python3
"""
Polished contributor report (HTML + charts + summary.md)
- Header card titled "Todd Pickell Contributions" with rank/totals and optional right-side image
- Vertical leaderboards (PRs, Reviews, Commits) with your bar highlighted + labels
- Scrollable, DESC-only sortable Top Contributors table
- Optional weekly trends
"""

import os
import glob
import shutil
import argparse
from datetime import datetime
import pandas as pd

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

def ensure_dir(p):
    os.makedirs(p, exist_ok=True)

def find_csv(dirpath: str, prefer_filtered: str, fallback: str) -> str:
    a = os.path.join(dirpath, prefer_filtered)
    b = os.path.join(dirpath, fallback)
    if os.path.exists(a):
        return a
    if os.path.exists(b):
        return b
    raise FileNotFoundError(f"Neither file exists: {a} or {b}")

def load_csv(path: str, required=True) -> pd.DataFrame:
    if not os.path.exists(path):
        if required:
            raise FileNotFoundError(f"Missing CSV: {path}")
        return pd.DataFrame()
    return pd.read_csv(path)

def leaderboard_chart(df: pd.DataFrame, col: str, out_png: str, title: str, topn: int = 15, highlight_login: str = None):
    if df.empty or col not in df.columns:
        return False
    d = df.nlargest(topn, col)[["login", col]].iloc[::-1]
    total_all = float(df[col].sum()) if df[col].sum() else 0.0

    labels = []
    colors = []
    for login in d["login"].astype(str).tolist():
        if highlight_login and str(login).lower() == str(highlight_login).lower():
            labels.append(f"{login} ★")
            colors.append("#ff7f0e")
        else:
            labels.append(login)
            colors.append("#1f77b4")
    plt.figure(figsize=(10, max(4, len(d)*0.5)))
    bars = plt.barh(labels, d[col], color=colors, edgecolor="black", linewidth=0.5)
    plt.title(title)
    plt.tight_layout()
    ax = plt.gca()
    for rect, val in zip(bars, d[col].tolist()):
        x = rect.get_width()
        y = rect.get_y() + rect.get_height()/2
        pct = (val/total_all*100.0) if total_all else 0.0
        pad = max(d[col].max()*0.01, 0.25)
        ax.text(x + pad, y, f"{int(val)}  ({pct:.1f}%)", va="center")
    plt.savefig(out_png, dpi=150, bbox_inches="tight")
    plt.close()
    return True

def weekly_counts(df: pd.DataFrame, date_col: str):
    if df.empty or date_col not in df.columns:
        return pd.DataFrame(columns=["week","count"])
    t = df.copy()
    t[date_col] = pd.to_datetime(t[date_col], errors="coerce")
    t = t.dropna(subset=[date_col])
    if t.empty:
        return pd.DataFrame(columns=["week","count"])
    t["week"] = t[date_col].dt.to_period("W").apply(lambda r: r.start_time.date())
    return t.groupby("week").size().reset_index(name="count").sort_values("week")

def line_chart(df: pd.DataFrame, x: str, y: str, out_png: str, title: str):
    if df.empty or x not in df.columns or y not in df.columns:
        return False
    plt.figure(figsize=(10, 5))
    plt.plot(df[x], df[y], marker="o")
    plt.xticks(rotation=30, ha="right")
    plt.title(title)
    plt.tight_layout()
    plt.savefig(out_png, dpi=150)
    plt.close()
    return True

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--compare-in", required=True)
    ap.add_argument("--raw-in")
    ap.add_argument("--out", default="out-polished")
    ap.add_argument("--focus-repo")
    ap.add_argument("--user")
    ap.add_argument("--header-image", help="Path to an image to show at right of header card")
    args = ap.parse_args()

    ensure_dir(args.out)
    charts = os.path.join(args.out, "charts")
    ensure_dir(charts)

    # Load contributors (prefer filtered)
    sum_path = find_csv(args.compare_in, "contributors_summary_filtered.csv", "contributors_summary.csv")
    df_sum = load_csv(sum_path, required=True).fillna(0)
    if "is_you" in df_sum.columns:
        df_sum = df_sum.drop(columns=["is_you"])
    cols = ["login", "total_prs", "total_reviews", "total_commits"]
    present = [c for c in cols if c in df_sum.columns]
    df_sum = df_sum[present]

    # Default sort desc
    if "total_prs" in df_sum.columns:
        df_sum = df_sum.sort_values(["total_prs"], ascending=False)
        default_sort_idx = present.index("total_prs")
        default_numeric = True
    elif "total_reviews" in df_sum.columns:
        df_sum = df_sum.sort_values(["total_reviews"], ascending=False)
        default_sort_idx = present.index("total_reviews")
        default_numeric = True
    elif "total_commits" in df_sum.columns:
        df_sum = df_sum.sort_values(["total_commits"], ascending=False)
        default_sort_idx = present.index("total_commits")
        default_numeric = True
    else:
        default_sort_idx = 0
        default_numeric = False

    # Images for leaderboards
    prs_png = os.path.join(charts, "leaderboard_prs.png")
    rvw_png = os.path.join(charts, "leaderboard_reviews.png")
    cmt_png = os.path.join(charts, "leaderboard_commits.png")
    if "total_prs" in df_sum.columns:
        leaderboard_chart(df_sum, "total_prs", prs_png, "Top Contributors by Pull Requests", highlight_login=args.user)
    if "total_reviews" in df_sum.columns:
        leaderboard_chart(df_sum, "total_reviews", rvw_png, "Top Contributors by Reviews", highlight_login=args.user)
    if "total_commits" in df_sum.columns:
        leaderboard_chart(df_sum, "total_commits", cmt_png, "Top Contributors by Commits", highlight_login=args.user)

    # Weekly trends
    pr_week_png, rv_week_png = None, None
    if args.raw_in:
        pull_path = os.path.join(args.raw_in, "pull_requests.csv")
        rev_path  = os.path.join(args.raw_in, "reviews.csv")
        df_pull = load_csv(pull_path, required=False)
        df_rev  = load_csv(rev_path, required=False)
        if args.focus_repo and not df_pull.empty and "repository" in df_pull.columns:
            df_pull = df_pull[df_pull["repository"] == args.focus_repo]
        if args.focus_repo and not df_rev.empty and "repository" in df_rev.columns:
            df_rev = df_rev[df_rev["repository"] == args.focus_repo]
        w_pr = weekly_counts(df_pull, "occurredAt")
        w_rv = weekly_counts(df_rev, "occurredAt")
        pr_week_png = os.path.join(charts, "prs_per_week.png")
        rv_week_png = os.path.join(charts, "reviews_per_week.png")
        line_chart(w_pr, "week", "count", pr_week_png, "Pull Requests per Week")
        line_chart(w_rv, "week", "count", rv_week_png, "Reviews Per Week")

    # Identify 'me' for header card
    who_idx = None
    df_sum_reset2 = df_sum.reset_index(drop=True)
    if args.user and "login" in df_sum_reset2.columns:
        idx_list2 = df_sum_reset2.index[df_sum_reset2["login"].str.lower()==args.user.lower()].tolist()
        if idx_list2:
            who_idx = idx_list2[0]
    if who_idx is None:
        who_idx = 0
    me = df_sum_reset2.iloc[who_idx]
    rank = who_idx + 1
    who = str(me.get("login",""))
    prs = int(me.get("total_prs",0)) if "total_prs" in df_sum_reset2.columns else 0
    rvs = int(me.get("total_reviews",0)) if "total_reviews" in df_sum_reset2.columns else 0
    cms = int(me.get("total_commits",0)) if "total_commits" in df_sum_reset2.columns else 0


    # Robust header image handling
    header_img_rel = None
    if args.header_image or args.compare_in:
        def norm_spaces(s):
            return s.replace("\u00A0", " ").replace("\u202F", " ").strip() if isinstance(s, str) else s

        found_src = None
        cands = []
        if args.header_image:
            cand = norm_spaces(args.header_image)
            cands = [cand, os.path.abspath(cand)]
            base = os.path.basename(cand)
            if args.compare_in:
                cands.append(os.path.join(args.compare_in, base))
                cands.append(os.path.join(args.compare_in, "charts", base))

        # Try exact candidates first
        for c in cands:
            if c and os.path.exists(c):
                found_src = c
                break

        # If not found, try auto-discovery in compare-in/charts
        charts_guess_dir = os.path.join(args.compare_in, "charts") if args.compare_in else None
        if not found_src and charts_guess_dir and os.path.isdir(charts_guess_dir):
            pngs = glob.glob(os.path.join(charts_guess_dir, "*.png"))
            # Prefer filenames containing "commit" (case-insensitive)
            priority = [p for p in pngs if "commit" in os.path.basename(p).lower()]
            pool = priority if priority else pngs
            if pool:
                # Pick most recent by mtime
                pool.sort(key=lambda p: os.path.getmtime(p), reverse=True)
                found_src = pool[0]

        if found_src:
            assets_dir = os.path.join(args.out, "assets")
            ensure_dir(assets_dir)
            dest = os.path.join(assets_dir, "header.png")
            try:
                import shutil
                shutil.copy2(found_src, dest)
                header_img_rel = "assets/header.png"
                print(f"[info] Header image copied from: {found_src} -> {dest}")
            except Exception as e:
                print(f"[warn] Failed to copy header image: {e}")
        else:
            if args.header_image:
                print(f"[warn] Header image not found: {args.header_image}")
            if args.compare_in:
                print(f"[info] Tried auto-discovery in: {charts_guess_dir}")
    # Build table
    table_headers = "".join([
        f'<th onclick="sortDesc({i}, {"true" if name!="login" else "false"})">{name}</th>'
        for i, name in enumerate(present)
    ])
    rows_html = ""
    for _, row in df_sum.iterrows():
        row_login = str(row.get('login',''))
        badge = ' ★' if args.user and row_login.lower()==args.user.lower() else ''
        cells = "".join([f"<td>{(str(row[c])+badge) if c=='login' else row[c]}</td>" for c in present])
        rows_html += f"<tr>{cells}</tr>\n"

    html_path = os.path.join(args.out, "contributor_report.html")
    today = datetime.now().strftime("%Y-%m-%d")
    focus_title = f" — {args.focus_repo}" if args.focus_repo else ""

    def img_charts(p):
        return f'<img src="charts/{os.path.basename(p)}" alt="{os.path.basename(p)}" style="max-width:100%;height:auto;">' if p and os.path.exists(p) else "<p><em>No data available.</em></p>"

    header_img_html = f'<div class="header-img"><img src="{header_img_rel}" alt="Header image"></div>' if header_img_rel else ""

    html = f"""<!doctype html>
<html>
<head>
  <meta charset="utf-8">
  <title>Contributor Activity Report{focus_title}</title>
  <style>
    body {{ font-family: system-ui,-apple-system,Segoe UI,Roboto,Helvetica,Arial,sans-serif; margin: 24px; }}
    h1,h2,h3 {{ margin: 0 0 10px 0; }}
    .card {{ border:1px solid #e5e7eb; border-radius:12px; padding:16px; box-shadow:0 1px 2px rgba(0,0,0,0.04); }}
    .muted {{ color:#6b7280; font-size:13px; }}
    table {{ border-collapse: collapse; width: 100%; }}
    th, td {{ text-align:left; padding:8px; border-bottom:1px solid #eee; }}
    th {{ background:#f8fafc; cursor:pointer; }}
    .table-scroll {{ max-height: 900px; overflow-y: auto; border:1px solid #e5e7eb; border-radius:10px; }}
    .lb img {{ width: 100%; height: auto; }}
    .header-flex {{ display: flex; align-items: center; justify-content: space-between; gap: 16px; }}
    .header-img {{ flex: 0 0 330px; display: flex; justify-content: center; align-items: center; }}
    .header-img img {{ height: 200px; border-radius: 16px; border: 1px solid #e5e7eb; box-shadow: 0 2px 6px rgba(0,0,0,0.1); object-fit: contain; }}
  </style>
  <script>
    function sortDesc(colIndex, numeric) {{
      var table = document.getElementById('top-contribs');
      var rows = Array.from(table.tBodies[0].rows);
      rows.sort(function(a, b) {{
        var A = a.cells[colIndex].innerText.trim();
        var B = b.cells[colIndex].innerText.trim();
        if (numeric) {{ A = parseFloat(A) || 0; B = parseFloat(B) || 0; }}
        if (A < B) return 1; if (A > B) return -1; return 0;
      }});
      var tbody = table.tBodies[0]; tbody.innerHTML = ''; rows.forEach(r => tbody.appendChild(r));
    }}
    document.addEventListener('DOMContentLoaded', function() {{
      var defaultCol = {default_sort_idx}; var defaultNumeric = {str(default_numeric).lower()}; sortDesc(defaultCol, defaultNumeric);
    }});
  </script>
</head>
<body>
  <h1>Contributor Activity Report{focus_title}</h1>
  <p class="muted">Generated {today}</p>

  <div class="card header-flex">
    <div class="header-text">
      <h2>Todd Pickell Contributions</h2>
      <p><strong>{who}</strong> is ranked <strong>#{rank}</strong>{(' for ' + args.focus_repo) if args.focus_repo else ''}.</p>
      <p><strong>Totals:</strong> PRs {prs} • Reviews {rvs} • Commits {cms}</p>
      <p class="muted" style="width: 500px; margin-top: 8px; font-size: 14px;">
        Throughout his time at Hatch, Todd has led contributions with consistent pull requests, code reviews,
        and commits — ensuring steady progress, collaboration, and technical expertise across the project.
      </p>
    </div>
    {header_img_html}
  </div>

  <div class="card">
    <h2>Leaderboards</h2>
    <div class="lb"><h3>Pull Requests</h3>{img_charts(prs_png)}</div>
    <div class="lb" style="margin-top:12px;"><h3>Reviews</h3>{img_charts(rvw_png)}</div>
    <div class="lb" style="margin-top:12px;"><h3>Commits</h3>{img_charts(cmt_png)}</div>
  </div>

  <div class="card">
    <h2>Top Contributors (click headers to sort high → low)</h2>
    <div class="table-scroll">
      <table id="top-contribs">
        <thead><tr>{table_headers}</tr></thead>
        <tbody>
          {rows_html}
        </tbody>
      </table>
    </div>
  </div>

  <div class="card">
    <h2>Activity Over Time</h2>
    <div class="lb"><h3>Pull Requests per Week</h3>{('<img src=\"charts/' + os.path.basename(pr_week_png) + '\" alt=\"PRS per week\" style=\"max-width:100%;height:auto;\">') if pr_week_png and os.path.exists(pr_week_png) else "<p class='muted'>Add --raw-in to show weekly PR trend.</p>"}</div>
    <div class="lb" style="margin-top:12px;"><h3>Reviews Per Week</h3>{('<img src=\"charts/' + os.path.basename(rv_week_png) + '\" alt=\"Reviews per week\" style=\"max-width:100%;height:auto;\">') if rv_week_png and os.path.exists(rv_week_png) else "<p class='muted'>Add --raw-in to show weekly review trend.</p>"}</div>
  </div>
</body>
</html>
"""
    with open(html_path, "w", encoding="utf-8") as f:
        f.write(html)

    # Brag summary
    brag_path = os.path.join(args.out, "brag_summary.md")
    if not df_sum.empty:
        df_sum_reset = df_sum.reset_index(drop=True)
        who_idx2 = None
        if args.user and "login" in df_sum_reset.columns:
            idx_list = df_sum_reset.index[df_sum_reset["login"].str.lower()==args.user.lower()].tolist()
            if idx_list:
                who_idx2 = idx_list[0]
        if who_idx2 is None:
            who_idx2 = 0
        me2 = df_sum_reset.iloc[who_idx2]
        rank2 = who_idx2 + 1
        who2 = str(me2.get("login",""))
        prs2 = int(me2.get("total_prs",0)) if "total_prs" in df_sum_reset.columns else 0
        rvs2 = int(me2.get("total_reviews",0)) if "total_reviews" in df_sum_reset.columns else 0
        cms2 = int(me2.get("total_commits",0)) if "total_commits" in df_sum_reset.columns else 0
        focus_suffix = f" for {args.focus_repo}" if args.focus_repo else ""
        brag = f"""## Contributor Highlight{(' — ' + args.focus_repo) if args.focus_repo else ''}
- **Rank:** #{rank2}
- **Contributor:** {who2}
- **Totals:** PRs {prs2} • Reviews {rvs2} • Commits {cms2}

**One-liner for resume/LinkedIn:**
Top contributor{focus_suffix} — {prs2} PRs, {rvs2} reviews, {cms2} commits.
"""
        with open(brag_path, "w", encoding="utf-8") as f:
            f.write(brag)

    print("Built report:", html_path)
    print("Brag summary:", brag_path)

if __name__ == "__main__":
    main()
