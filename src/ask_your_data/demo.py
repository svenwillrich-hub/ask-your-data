"""A small, reproducible sales database. All data is synthetic."""

import duckdb

SQL = """
SELECT setseed(0.42);
CREATE TABLE customers AS
SELECT i AS customer_id,
       ['North', 'South', 'East', 'West'][1 + (hash(i) % 4)::int] AS region,
       ['Retail', 'Retail', 'Industry', 'Public'][1 + (hash(i * 7) % 4)::int] AS segment
FROM range(1, 401) t(i);
CREATE TABLE products AS
SELECT i AS product_id,
       ['Tools', 'Machines', 'Spare parts', 'Services'][1 + (i % 4)] AS category,
       ['Tool', 'Machine', 'Part', 'Service'][1 + (i % 4)] || ' ' || lpad(i::varchar, 2, '0') AS name,
       ([40, 900, 25, 150][1 + (i % 4)] * (0.7 + (hash(i) % 60) / 100.0))::decimal(10, 2) AS list_price,
       ([24, 610, 11, 95][1 + (i % 4)] * (0.7 + (hash(i) % 60) / 100.0))::decimal(10, 2) AS unit_cost
FROM range(1, 25) t(i);
CREATE TABLE orders AS
WITH base AS (
    SELECT i AS order_id, 1 + (hash(i * 13) % 400)::int AS customer_id,
           1 + (hash(i * 31) % 24)::int AS product_id,
           DATE '2024-01-01' + (sqrt((hash(i * 17) % 1000000) / 1000000.0) * 730)::int AS order_date,
           1 + (hash(i * 5) % 6)::int AS quantity,
           [0, 0, 0, 0.05, 0.1, 0.15][1 + (hash(i * 3) % 6)::int] AS discount,
           (hash(i * 11) % 1000) / 1000.0 AS r
    FROM range(1, 12001) t(i)
)
SELECT order_id, customer_id, product_id, order_date, quantity, discount,
       list_price AS unit_price,
       r < CASE category WHEN 'Tools' THEN 0.09 WHEN 'Machines' THEN 0.05
                         WHEN 'Spare parts' THEN 0.12 ELSE 0.01 END AS returned
FROM base JOIN products USING (product_id);
"""


def connect() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    con.execute(SQL)
    # From here on the connection can neither read files nor change its own settings.
    con.execute("SET enable_external_access = false; SET lock_configuration = true")
    return con
