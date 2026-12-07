import sqlite3

import pandas as pd

from fillrate.daily import build

DAY = "2026-11-30"


def db():
    con = sqlite3.connect(":memory:")
    pd.DataFrame({"item_id": ["A", "B", "C", "D", "E"], "description": list("abcde"),
                  "status": ["A", "A", "A", "A", "D"]}).to_sql("items", con, index=False)
    # every item ordered 10 and shipped 4 today; B also short on two earlier days
    lines = [(i, DAY, "WH", it, 10, 4, 10.0) for i, it in enumerate("ABCDE")]
    lines += [(10, "2026-11-25", "WH", "B", 5, 0, 10.0), (11, "2026-11-27", "WH", "B", 5, 0, 10.0)]
    pd.DataFrame(lines, columns=["line_id", "order_date", "warehouse", "item_id", "qty_ordered", "qty_shipped",
                                 "unit_price"]).to_sql("order_lines", con, index=False)
    pd.DataFrame({"stock_date": DAY, "warehouse": "WH", "item_id": list("ABCDE"),
                  "system_on_hand": [8, 0, 0, 0, 0]}).to_sql("stock_daily", con, index=False)
    pd.DataFrame({"item_id": ["C", "D"], "warehouse": "WH", "order_date": "2026-11-20",
                  "due_date": ["2026-11-28", "2026-12-03"], "received_date": [None, None]}
                 ).to_sql("purchase_orders", con, index=False)
    return con


def test_each_item_gets_the_right_likely_cause():
    df = build(db(), DAY, "WH").set_index("item_id")
    assert df.loc["A", "likely_cause"] == "System shows stock"
    assert df.loc["B", "likely_cause"] == "No open purchase order"
    assert df.loc["C", "likely_cause"] == "Purchase order overdue"
    assert df.loc["D", "likely_cause"] == "Ran out before PO arrived"
    assert df.loc["E", "likely_cause"] == "Discontinued but still ordered"


def test_repeat_count_and_lost_sales():
    df = build(db(), DAY, "WH").set_index("item_id")
    assert df.loc["B", "short_days_14"] == 3
    assert df.loc["A", "lost_sales"] == 60


def test_top_n_with_a_value_floor():
    df = build(db(), DAY, "WH", top_n=2, min_lost_sales=1000)
    assert len(df) == 2
