"""Build the daily unfilled-orders report: an Excel file for the team and a short email summary.

Usage:
    python -m fillrate.daily --db demo_data/halden_ops.db --warehouse Northgate --date 2026-11-30 --out output
    add --email to send it (SMTP settings from environment variables: SMTP_HOST, SMTP_PORT,
    SMTP_USER, SMTP_PASSWORD, MAIL_FROM, MAIL_TO)
"""
from __future__ import annotations

import argparse
import os
import smtplib
import sqlite3
from email.message import EmailMessage
from pathlib import Path

import pandas as pd

SQL = (Path(__file__).resolve().parent.parent / "sql" / "unfilled_lines_daily.sql").read_text()
TEAM_COLUMNS = ["Shelf count", "Comment", "Owner"]           # filled in by the team


def build(con, report_date: str, warehouse: str, top_n=25, min_lost_sales=250.0) -> pd.DataFrame:
    return pd.read_sql(SQL, con, params=dict(report_date=report_date, warehouse=warehouse,
                                             top_n=top_n, min_lost_sales=min_lost_sales))


def summary(df: pd.DataFrame, report_date: str, warehouse: str) -> str:
    if df.empty:
        return f"Every order line at {warehouse} was filled in full on {report_date}."
    by_cause = (df.groupby("likely_cause").agg(items=("item_id", "count"), lost=("lost_sales", "sum"))
                  .sort_values("lost", ascending=False))
    repeat = int((df.short_days_14 >= 3).sum())
    lines = [f"Orders not filled in full at {warehouse} on {report_date}: {len(df)} items, "
             f"{int(df.qty_short.sum()):,} units, ${df.lost_sales.sum():,.0f} of sales not shipped.",
             f"{repeat} of them have also come up short on 3 or more of the last 14 days.", "", "By likely cause:"]
    lines += [f"  {cause}: {int(r['items'])} item{'s' if r['items'] != 1 else ''}, ${r['lost']:,.0f}"
              for cause, r in by_cause.iterrows()]
    return "\n".join(lines)


def write_excel(df: pd.DataFrame, path: Path):
    out = df.rename(columns={
        "rank": "Rank", "item_id": "Item", "description": "Description", "qty_short": "Qty short",
        "qty_ordered": "Qty ordered", "lost_sales": "Sales not shipped ($)", "system_on_hand": "System on hand",
        "short_days_14": "Days short (last 14)", "po_due_date": "Open PO due", "status": "Status",
        "likely_cause": "Likely cause", "next_step": "Next step"})
    for c in TEAM_COLUMNS:
        out[c] = ""
    with pd.ExcelWriter(path, engine="xlsxwriter") as xw:
        out.to_excel(xw, "Unfilled orders", index=False)
        wb, ws = xw.book, xw.sheets["Unfilled orders"]
        head = wb.add_format({"bold": True, "bg_color": "#EDE7DC", "border": 0, "text_wrap": True, "valign": "top"})
        money = wb.add_format({"num_format": "#,##0"})
        team = wb.add_format({"bg_color": "#FFF6D6"})
        repeat = wb.add_format({"font_color": "#A23B2A", "bold": True})
        for j, c in enumerate(out.columns):
            ws.write(0, j, c, head)
        widths = {"Description": 34, "Likely cause": 28, "Next step": 44, "Comment": 30}
        for j, c in enumerate(out.columns):
            ws.set_column(j, j, widths.get(c, 13), money if c == "Sales not shipped ($)" else None)
        n = len(out)
        for c in TEAM_COLUMNS:
            j = out.columns.get_loc(c)
            ws.conditional_format(1, j, n, j, {"type": "no_errors", "format": team})
        j = out.columns.get_loc("Days short (last 14)")
        ws.conditional_format(1, j, n, j, {"type": "cell", "criteria": ">=", "value": 3, "format": repeat})
        ws.freeze_panes(1, 2)
        ws.autofilter(0, 0, n, len(out.columns) - 1)


def write_html(df: pd.DataFrame, body: str, path: Path):
    """The email body: the summary, then the items, most costly first."""
    import html
    head = "".join(f"<p style='margin:0 0 6px'>{html.escape(l) or '&nbsp;'}</p>" for l in body.split("\n"))
    rows = "".join(
        f"<tr><td>{r.rank}</td><td>{html.escape(r.item_id)}<div style='color:#6b655c;font-size:12px'>"
        f"{html.escape(r.description)}</div></td><td class=n>{int(r.qty_short)}</td><td class=n>${r.lost_sales:,.0f}</td>"
        f"<td class=n{' style=color:#a23b2a;font-weight:600' if r.short_days_14 >= 3 else ''}>{int(r.short_days_14)}</td>"
        f"<td>{html.escape(r.likely_cause)}</td><td>{html.escape(r.next_step)}</td></tr>"
        for r in df.itertuples())
    path.write_text(f"""<!DOCTYPE html><html><head><meta charset="utf-8"><style>
body{{margin:0;background:#faf7f2;color:#1f1d1a;font:14px/1.5 Inter,system-ui,sans-serif}}
.w{{max-width:1000px;margin:0 auto;padding:28px}} h1{{font-size:20px;margin:0 0 12px}}
table{{border-collapse:collapse;width:100%;margin-top:16px;font-variant-numeric:tabular-nums}}
th{{text-align:left;font-size:12px;color:#6b655c;border-bottom:1px solid #d9d1c2;padding:6px 8px;font-weight:600}}
td{{padding:7px 8px;border-bottom:1px solid #ebe5da;vertical-align:top}} .n{{text-align:right}}
</style></head><body><div class="w"><h1>Orders not filled in full today</h1>{head}
<table><tr><th>#</th><th>Item</th><th class=n>Qty short</th><th class=n>Sales not shipped</th>
<th class=n>Days short<br>(last 14)</th><th>Likely cause</th><th>Next step</th></tr>{rows}</table>
</div></body></html>""", encoding="utf-8")


def email(body: str, attachment: Path | None, subject: str, html_path: Path | None = None):
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = os.environ["MAIL_FROM"], os.environ["MAIL_TO"], subject
    msg.set_content(body)
    if html_path:
        msg.add_alternative(html_path.read_text(encoding="utf-8"), subtype="html")
    if attachment:
        msg.add_attachment(attachment.read_bytes(), maintype="application",
                           subtype="vnd.openxmlformats-officedocument.spreadsheetml.sheet", filename=attachment.name)
    with smtplib.SMTP(os.environ["SMTP_HOST"], int(os.environ.get("SMTP_PORT", 587))) as s:
        s.starttls()
        s.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
        s.send_message(msg)


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--db", required=True)
    p.add_argument("--warehouse", required=True)
    p.add_argument("--date", required=True)
    p.add_argument("--out", default="output")
    p.add_argument("--email", action="store_true")
    a = p.parse_args(argv)
    con = sqlite3.connect(a.db)
    df = build(con, a.date, a.warehouse)
    body = summary(df, a.date, a.warehouse)
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    xlsx = page = None
    if not df.empty:
        xlsx = out / f"unfilled_orders_{a.warehouse}_{a.date}.xlsx"
        page = out / f"unfilled_orders_{a.warehouse}_{a.date}.html"
        write_excel(df, xlsx)
        write_html(df, body, page)
    print(body)
    if a.email:
        email(body, xlsx, f"Orders not filled in full, {a.warehouse}, {a.date}", page)


if __name__ == "__main__":
    main()
