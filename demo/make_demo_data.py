"""Simulate 120 days of orders, stock and purchasing for Halden Supply, a fictional trade supplies distributor.

Every short shipment in the data has a real cause built into the simulation:
    - the system shows stock the shelf doesn't have (stock records wrong, about 4% of item-warehouses)
    - stock ran out and the purchase order is late (vendor delays)
    - stock ran out and nobody reordered (reordering switched off for about 3% of items)
    - the item is discontinued but customers still order it
The daily report has to work these out from the data alone, the same way it would in a real warehouse.

Usage: python make_demo_data.py --out demo_data
"""
import argparse
import sqlite3
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

SEED = 11
DAYS = 120
START = date(2026, 8, 3)
WAREHOUSES = ["Northgate", "Riverside", "Eastport"]
CATEGORIES = {"Plumbing": (8, 60), "Electrical": (5, 45), "HVAC": (20, 120), "Tools": (15, 90),
              "Fasteners": (4, 25), "Safety": (6, 40)}


def main(out):
    rng = np.random.default_rng(SEED)
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)

    n_items = 600
    cats = rng.choice(list(CATEGORIES), n_items)
    items = pd.DataFrame({
        "item_id": [f"HS-{i:05d}" for i in range(1, n_items + 1)],
        "description": [f"{c} item {i:03d}, {rng.choice(['each', 'box of 10', 'pack of 50'])}" for i, c in enumerate(cats, 1)],
        "category": cats,
        "unit_price": [round(float(rng.uniform(*CATEGORIES[c])), 2) for c in cats],
        "status": rng.choice(["A", "D", "I"], n_items, p=[.955, .035, .01]),
        "lead_time_days": rng.choice([3, 5, 7, 10], n_items, p=[.3, .4, .2, .1]),
        "vendor": rng.choice([f"Vendor {v}" for v in "ABCDEFGH"], n_items),
    })
    no_reorder = set(rng.choice(items.item_id[items.status == "A"], 18, replace=False))
    late_vendors = {"Vendor C": 6, "Vendor F": 9}                       # extra days these vendors often run late

    lines, snaps, pos, truth = [], [], [], []
    line_id = po_no = 0
    for _, it in items.iterrows():
        for wh in WAREHOUSES:
            rate = rng.gamma(1.2, 0.45) * (0.35 if it.status != "A" else 1)   # order lines per day
            mean_qty = rng.uniform(2, 9)
            daily = rate * mean_qty
            rop = daily * (it.lead_time_days + 9)                        # reorder point, with safety stock
            order_qty = max(12, round(daily * 14))
            physical = round(rop * 1.8)
            phantom = int(rng.integers(6, 30)) if rng.random() < .04 else 0
            system = physical
            truth.append((it.item_id, wh, phantom > 0, it.item_id in no_reorder, it.vendor in late_vendors))
            open_pos = []                                                # (po_no, due_day, qty)
            for d in range(DAYS):
                day = START + timedelta(days=d)
                # receive purchase orders due today
                for po in [p for p in open_pos if p[1] == d]:
                    physical += po[2]; system += po[2]
                    open_pos.remove(po)
                    pos[po[3]]["received_date"] = day.isoformat()
                # phantom stock appears when a delivery is mis-shelved, partway through the period
                if phantom and d == 20:
                    system += phantom
                # orders
                for _ in range(rng.poisson(rate)):
                    q = int(max(1, rng.poisson(mean_qty)))
                    ship = min(q, physical)
                    physical -= ship; system -= ship
                    line_id += 1
                    lines.append((line_id, f"SO-{day:%y%m%d}-{line_id:06d}", day.isoformat(), wh, it.item_id, q, ship,
                                  it.unit_price))
                # reorder on what the system believes
                on_order = sum(p[2] for p in open_pos)
                if it.status == "A" and it.item_id not in no_reorder and system + on_order <= rop:
                    delay = int(rng.integers(0, late_vendors.get(it.vendor, 2) + 1))
                    po_no += 1
                    pos.append(dict(po_no=f"PO-{po_no:06d}", item_id=it.item_id, warehouse=wh,
                                    order_date=day.isoformat(), qty=order_qty,
                                    due_date=(day + timedelta(days=int(it.lead_time_days))).isoformat(),
                                    received_date=None))
                    open_pos.append((po_no, d + it.lead_time_days + delay, order_qty, len(pos) - 1))
                snaps.append((day.isoformat(), wh, it.item_id, max(system, 0)))

    lines = pd.DataFrame(lines, columns=["line_id", "order_no", "order_date", "warehouse", "item_id",
                                         "qty_ordered", "qty_shipped", "unit_price"])
    stock = pd.DataFrame(snaps, columns=["stock_date", "warehouse", "item_id", "system_on_hand"])
    pos = pd.DataFrame(pos)

    db = out / "halden_ops.db"
    db.unlink(missing_ok=True)
    con = sqlite3.connect(db)
    items.to_sql("items", con, index=False)
    lines.to_sql("order_lines", con, index=False)
    stock.to_sql("stock_daily", con, index=False)
    pos.to_sql("purchase_orders", con, index=False)
    # What the simulation built in. The report never reads this; it's only used to test how well the
    # report's "likely cause" rule finds the real problems.
    pd.DataFrame(truth, columns=["item_id", "warehouse", "stock_record_wrong", "reorder_off", "late_vendor"]
                 ).to_sql("simulation_truth", con, index=False)
    con.executescript("""
        CREATE INDEX ix_lines ON order_lines(order_date, warehouse, item_id);
        CREATE INDEX ix_stock ON stock_daily(stock_date, warehouse, item_id);
        CREATE INDEX ix_po ON purchase_orders(item_id, warehouse);""")
    con.commit(); con.close()
    short = (lines.qty_ordered > lines.qty_shipped).mean()
    print(f"Wrote {len(lines):,} order lines ({short:.1%} short), {len(pos):,} purchase orders to {db}")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--out", default="demo_data")
    main(p.parse_args().out)
