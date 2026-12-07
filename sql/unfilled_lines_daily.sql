-- Daily report of order lines not filled in full, for one warehouse.
-- Parameters: :report_date (YYYY-MM-DD), :warehouse, :top_n, :min_lost_sales
--
-- For each item that came up short today: how much was short, what it cost in sales,
-- how often it has happened lately, and the most likely reason, worked out from stock and purchasing data.

WITH short_lines AS (
    SELECT item_id,
           qty_ordered,
           qty_ordered - qty_shipped                    AS qty_short,
           (qty_ordered - qty_shipped) * unit_price     AS lost_sales
    FROM order_lines
    WHERE order_date = :report_date
      AND warehouse  = :warehouse
      AND qty_shipped < qty_ordered
),
item_totals AS (
    SELECT item_id,
           SUM(qty_short)          AS qty_short,
           SUM(qty_ordered)        AS qty_ordered,
           ROUND(SUM(lost_sales), 2) AS lost_sales
    FROM short_lines
    GROUP BY item_id
),
-- how many of the last 14 days this item came up short (today included)
recent AS (
    SELECT item_id, COUNT(DISTINCT order_date) AS short_days_14
    FROM order_lines
    WHERE warehouse = :warehouse
      AND order_date >  date(:report_date, '-14 days')
      AND order_date <= :report_date
      AND qty_shipped < qty_ordered
    GROUP BY item_id
),
-- the earliest purchase order that is placed but not yet received
open_po AS (
    SELECT item_id, MIN(due_date) AS po_due_date, COUNT(*) AS open_pos
    FROM purchase_orders
    WHERE warehouse = :warehouse
      AND order_date <= :report_date
      AND (received_date IS NULL OR received_date > :report_date)
    GROUP BY item_id
),
ranked AS (
    SELECT t.*,
           ROW_NUMBER() OVER (ORDER BY t.lost_sales DESC, t.qty_short DESC, t.item_id) AS item_rank
    FROM item_totals t
)
SELECT
    r.item_rank                                   AS rank,
    r.item_id,
    i.description,
    r.qty_short,
    r.qty_ordered,
    r.lost_sales,
    s.system_on_hand,
    COALESCE(rc.short_days_14, 0)                 AS short_days_14,
    p.po_due_date,
    CASE i.status WHEN 'A' THEN 'Active' WHEN 'D' THEN 'Discontinued' WHEN 'I' THEN 'Inactive' END AS status,
    CASE
        WHEN i.status IN ('D', 'I')       THEN 'Discontinued but still ordered'
        WHEN s.system_on_hand > 0         THEN 'System shows stock'
        WHEN p.po_due_date < :report_date THEN 'Purchase order overdue'
        WHEN p.po_due_date IS NOT NULL    THEN 'Ran out before PO arrived'
        ELSE                                   'No open purchase order'
    END                                           AS likely_cause,
    CASE
        WHEN i.status IN ('D', 'I')       THEN 'Sales: offer a substitute and stop taking orders'
        WHEN s.system_on_hand > 0         THEN 'Warehouse: count the shelf and correct the record'
        WHEN p.po_due_date < :report_date THEN 'Purchasing: chase the vendor'
        WHEN p.po_due_date IS NOT NULL    THEN 'Purchasing: review the reorder point'
        ELSE                                   'Purchasing: place an order today'
    END                                           AS next_step
FROM ranked r
JOIN items i              ON i.item_id = r.item_id
LEFT JOIN stock_daily s   ON s.item_id = r.item_id AND s.warehouse = :warehouse AND s.stock_date = :report_date
LEFT JOIN recent rc       ON rc.item_id = r.item_id
LEFT JOIN open_po p       ON p.item_id = r.item_id
WHERE r.item_rank <= :top_n OR r.lost_sales >= :min_lost_sales
ORDER BY r.item_rank;
