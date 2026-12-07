# Orders not filled in full: what it costs, and who should fix it

When a distributor can't fill an order line in full, the missing part is usually a lost sale. Most teams see these as a daily list of items and quantities. The list says what was missed. It doesn't say what it cost, why it happened, or whose job it is to fix it, so the same items come back the next day.

This project turns that list into something people can act on. Every morning it produces:
- **items ranked by the sales they cost,** not by units
- **a likely cause and an owner for each item,** worked out from stock and purchasing data
- **a count of how often each item has come up short lately,** so repeat problems stand out

A look back over 120 days then shows where the lost sales really come from.

It runs on a made-up trade supplies distributor, Halden Supply: 600 plumbing, electrical, HVAC, tools, fasteners and safety items, 3 warehouses and 118,000 order lines. The simulation builds in the usual problems: wrong stock records, late vendors, items nobody reordered and discontinued items customers still order.

![The daily email: summary by cause, then each item with sales lost, repeat count, likely cause and next step](images/daily_report_top.png)

## What it found

Over 120 days, Halden filled 95.5% of the units ordered. The other 4.5% cost **$1.01M of sales**, 4.5% of the $22.6M ordered.

![Most sales not shipped came from items nobody had reordered](images/lost_sales_by_cause.png)

- **36% ($358K) came from items with no purchase order open.** Stock ran out and nothing was on its way. This is the cheapest problem to fix: check the reorder settings for these items.
- **28% ($278K) was discontinued items that customers still ordered.** Each one should either be blocked from ordering or come with a suggested substitute.
- **31% came from purchase orders that were late or arrived too late.**
    - The 15% from overdue POs is a vendor conversation.
    - The 16% where stock ran out before an on-time PO arrived means reorder points are set too low.
- **6% ($62K) was items the system showed in stock that weren't on the shelf.** It's the smallest amount, but it repeats until someone counts the shelf, and every one makes the stock figures less trustworthy.

![A few items cause most of the lost sales](images/pareto.png)

**A few items cause most of it.** 50 item-warehouses, 5% of those that ever came up short, account for 54% of the sales lost. 59 of them came up short on 20 or more days, and those alone cost 48%. A weekly review of that short list would do more than chasing every item every day.

## How well the "likely cause" rule works

Because the simulation knows which problems it built in, I could test the rule against them:

- **"System shows stock" was right every time it fired.** It flagged 42 of the 63 wrong stock records. Of the other 21, 18 never caused a missed sale, and 3 were discontinued items, which the rule correctly labels as discontinued first.
- **"No open purchase order" was right every time,** on items with reordering switched off or discontinued.
- **"Purchase order overdue" was right for 83% of the sales it covered.** The rest were orders from vendors that were only slightly late.

This is a simulation, so real data will be messier. That's why the report says *likely* cause, and why the warehouse confirms with a shelf count before anything is changed.

## How the report works

The daily report is one SQL query ([`sql/unfilled_lines_daily.sql`](sql/unfilled_lines_daily.sql)), run for each warehouse and day:

1. **Find today's order lines that weren't filled in full,** and total them by item: units short, units ordered, sales not shipped.
2. **Rank by sales not shipped.** Keep the top 25, plus anything over $250, so a costly item is never cut off by a long list of cheap ones.
3. **Count how many of the last 14 days** each item came up short. Three or more is highlighted.
4. **Work out the likely cause,** checking these conditions in order:

| If... | Likely cause | Next step |
| --- | --- | --- |
| the item is discontinued or inactive | Discontinued but still ordered | Sales: offer a substitute and stop taking orders |
| the system still shows stock | System shows stock | Warehouse: count the shelf and correct the record |
| an open PO is past its due date | Purchase order overdue | Purchasing: chase the vendor |
| an open PO isn't due yet | Ran out before PO arrived | Purchasing: review the reorder point |
| there's no open PO | No open purchase order | Purchasing: place an order today |

5. **Send it.** The email body has the summary and the list. The attached Excel file has filters, a frozen header, repeat items in red and shaded columns for the team to fill in (shelf count, comment, owner). On a day when everything ships in full, it sends one line saying so.

The 120-day analysis ([`fillrate/trends.py`](fillrate/trends.py)) runs the same SQL for every day and warehouse, so the history and the daily email can never disagree.

## Run it yourself

```bash
pip install -r requirements.txt
python demo/make_demo_data.py --out demo_data
python -m fillrate.daily --db demo_data/halden_ops.db --warehouse Northgate --date 2026-11-30 --out output
python -m fillrate.trends --db demo_data/halden_ops.db --out output --images images
python -m pytest tests
```

Add `--email` to the daily command to send it. The mail settings come from environment variables, never the code.

## In a real setup I'd add

- **A scheduled send** once the overnight data load has finished, not at a fixed clock time.
- **A feedback loop.** The team's shelf counts and comments should flow back, so a fixed record stops being flagged and the rule can be checked against what people actually found.
- **Backorders.** A line shipped later isn't fully lost, so track what share of the shortfall is recovered within a week.
- **Sales lost by customer.** A big account shorted three days running is worth a call.
- **A monthly view by vendor and buyer,** so the late-PO and reorder-point problems reach the people who can fix them.

## About the data

All data is made up, generated by [`demo/make_demo_data.py`](demo/make_demo_data.py). Halden Supply is fictional. No employer code or data is used.

## Files

| Path | What's in it |
| --- | --- |
| [`sql/unfilled_lines_daily.sql`](sql/unfilled_lines_daily.sql) | The daily report: totals, ranking, repeat count, likely cause and next step |
| [`fillrate/daily.py`](fillrate/daily.py) | Runs it for one warehouse and day; Excel file, HTML email |
| [`fillrate/trends.py`](fillrate/trends.py) | The 120-day analysis and charts, plus the check of the cause rule |
| [`demo/make_demo_data.py`](demo/make_demo_data.py) | The simulation |
| [`tests/`](tests/test_daily.py) | Tests for each cause, the repeat count and the ranking |

---

**Maaz Bin Salman**, Senior Data Analyst · [Portfolio](https://maazbinsalman.github.io) · [LinkedIn](https://www.linkedin.com/in/maazbinsalman/)
