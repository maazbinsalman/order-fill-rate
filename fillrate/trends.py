"""Look back over every day: how much unfilled orders cost, why, and which items keep doing it.

Runs the same SQL as the daily report for every warehouse and day (no top-25 cut), so the
history and the daily email can never disagree. With the demo data it also measures how well the
"likely cause" rule finds the problems the simulation built in.

Usage: python -m fillrate.trends --db demo_data/halden_ops.db --out output --images images
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd

from .daily import build

INK, MUTED, GRID, ACCENT, GREY = "#1f1d1a", "#6b655c", "#e7e1d6", "#2f5d50", "#b9b2a6"


def history(con) -> pd.DataFrame:
    days = [r[0] for r in con.execute("SELECT DISTINCT order_date FROM order_lines ORDER BY 1")]
    whs = [r[0] for r in con.execute("SELECT DISTINCT warehouse FROM order_lines ORDER BY 1")]
    frames = [build(con, d, w, top_n=100000, min_lost_sales=0).assign(report_date=d, warehouse=w)
              for d in days for w in whs]
    h = pd.concat([f for f in frames if len(f)], ignore_index=True)
    for c in ["qty_short", "qty_ordered", "lost_sales", "system_on_hand", "short_days_14"]:
        h[c] = pd.to_numeric(h[c])
    return h


def rule_accuracy(con, h: pd.DataFrame) -> dict:
    """Of the lost sales the rule put down to each cause, how much really had that problem built in?"""
    truth = pd.read_sql("SELECT * FROM simulation_truth", con)
    for c in ["stock_record_wrong", "reorder_off", "late_vendor"]:
        truth[c] = truth[c].astype(bool)
    items = pd.read_sql("SELECT item_id, status FROM items", con)
    x = h.merge(truth, on=["item_id", "warehouse"]).merge(items, on="item_id", suffixes=("", "_code"))
    checks = {
        "System shows stock": x.stock_record_wrong,
        "No open purchase order": x.reorder_off | (x.status_code != "A"),
        "Purchase order overdue": x.late_vendor,
    }
    out = {}
    for cause, real in checks.items():
        flagged = x.likely_cause == cause
        out[cause] = dict(precision=float((x.lost_sales[flagged & real]).sum() / x.lost_sales[flagged].sum()))
    # how many of the item-warehouses with a wrong stock record did the rule flag at least once?
    wrong = truth[truth.stock_record_wrong]
    caught = h[h.likely_cause == "System shows stock"][["item_id", "warehouse"]].drop_duplicates()
    hit = wrong.merge(caught, on=["item_id", "warehouse"])
    out["System shows stock"].update(found=len(hit), of=len(wrong))
    return out


def chart_causes(by_cause: pd.DataFrame, path: Path):
    fig, ax = plt.subplots(figsize=(9, 3.6), dpi=150)
    d = by_cause.sort_values("lost_sales")
    ax.barh(d.index, d.lost_sales / 1e3, color=[ACCENT if i == len(d) - 1 else GREY for i in range(len(d))], height=.62)
    for i, (v, share) in enumerate(zip(d.lost_sales, d.share)):
        ax.text(v / 1e3 + 4, i, f"${v/1e3:,.0f}K  ({share:.0%})", va="center", fontsize=9.5, color=INK)
    ax.set_xlim(0, d.lost_sales.max() / 1e3 * 1.3)
    for s in ax.spines.values():
        s.set_visible(False)
    ax.set_xticks([]); ax.tick_params(length=0, labelsize=10, colors=INK)
    ax.set_title("Most sales not shipped came from items nobody had reordered\nSales not shipped by likely cause, 120 days, 3 warehouses", loc="left", fontsize=11.5,
                 color=INK, pad=10)
    fig.tight_layout(); fig.savefig(path, facecolor="white"); plt.close(fig)


def chart_pareto(items: pd.DataFrame, path: Path, top: int):
    c = items.lost_sales.sort_values(ascending=False).cumsum() / items.lost_sales.sum() * 100
    share_items = pd.Series(range(1, len(c) + 1)) / len(c) * 100
    fig, ax = plt.subplots(figsize=(9, 3.6), dpi=150)
    ax.plot(share_items, c.values, color=ACCENT, lw=2)
    ax.axvline(top / len(c) * 100, color=MUTED, lw=1, ls="--")
    ax.annotate(f"Top {top} item-warehouses ({top/len(c):.0%})\n= {c.iloc[top-1]:.0f}% of sales not shipped",
                xy=(top / len(c) * 100, c.iloc[top - 1]), xytext=(top / len(c) * 100 + 8, c.iloc[top - 1] - 28),
                fontsize=9.5, color=INK, arrowprops=dict(arrowstyle="-", color=MUTED, lw=.8))
    ax.set_xlim(0, 100); ax.set_ylim(0, 102)
    ax.set_xlabel("Share of item-warehouses that ever came up short (%)", fontsize=9.5, color=MUTED)
    ax.set_ylabel("Cumulative share of\nsales not shipped (%)", fontsize=9.5, color=MUTED)
    for k in ("top", "right"):
        ax.spines[k].set_visible(False)
    ax.spines["left"].set_color(GRID); ax.spines["bottom"].set_color(GRID)
    ax.tick_params(length=0, labelsize=9, colors=MUTED); ax.grid(color=GRID, lw=.6)
    ax.set_title("A few items cause most of the lost sales", loc="left", fontsize=11.5, color=INK, pad=10)
    fig.tight_layout(); fig.savefig(path, facecolor="white"); plt.close(fig)


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--db", required=True)
    p.add_argument("--out", default="output")
    p.add_argument("--images", default="images")
    a = p.parse_args(argv)
    con = sqlite3.connect(a.db)
    out, img = Path(a.out), Path(a.images)
    out.mkdir(parents=True, exist_ok=True); img.mkdir(parents=True, exist_ok=True)

    lines = pd.read_sql("SELECT qty_ordered, qty_shipped, unit_price FROM order_lines", con)
    ordered_sales = float((lines.qty_ordered * lines.unit_price).sum())
    h = history(con)
    h.to_csv(out / "unfilled_history.csv", index=False)

    by_cause = h.groupby("likely_cause").agg(lost_sales=("lost_sales", "sum"), item_days=("item_id", "count"))
    by_cause["share"] = by_cause.lost_sales / by_cause.lost_sales.sum()
    items = h.groupby(["item_id", "warehouse"]).agg(lost_sales=("lost_sales", "sum"), days=("report_date", "nunique"))
    top = 50
    top_share = items.lost_sales.nlargest(top).sum() / items.lost_sales.sum()
    chronic = items[items.days >= 20]

    m = dict(
        days=int(h.report_date.nunique()), warehouses=int(h.warehouse.nunique()),
        ordered_sales=ordered_sales, lost_sales=float(h.lost_sales.sum()),
        unit_fill_rate=float(1 - (lines.qty_ordered - lines.qty_shipped).sum() / lines.qty_ordered.sum()),
        item_warehouses_short=len(items), top_n=top, top_share=float(top_share),
        chronic_items=len(chronic), chronic_share=float(chronic.lost_sales.sum() / items.lost_sales.sum()),
        by_cause=by_cause.round(4).to_dict("index"),
    )
    try:
        m["rule_accuracy"] = rule_accuracy(con, h)
    except Exception:  # real data has no simulation_truth table
        pass
    (out / "trends.json").write_text(json.dumps(m, indent=2))
    chart_causes(by_cause, img / "lost_sales_by_cause.png")
    chart_pareto(items, img / "pareto.png", top)
    print(json.dumps(m, indent=2))


if __name__ == "__main__":
    main()
