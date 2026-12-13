"""Build the demo warehouse: a small DuckDB star schema for a fictional D2C brand.

**Haldi & Hive** is made up. It sells snacks, drinks, personal care and home products
online across 14 Indian cities. Two years of orders (Dec 2024 to Nov 2026), built by
simulating customers: each one is acquired on some day through some channel, places a
first order, and keeps coming back with a probability that depends on who they are.

Tables (``python -m app.cli generate`` prints their sizes):

    dim_date               one row per day, with the festive season flagged
    dim_channel            how customers were acquired (Instagram Ads, Google Search, ...)
    dim_customer           segment, city, state, region, acquisition channel, cohort month
    dim_product            product and category
    fact_orders            one row per order: date, customer, status, first-order flag
    fact_order_lines       one row per product in an order: quantity, gross, discount, net
    fact_marketing_spend   spend per day per channel

Three stories are planted on purpose, so the dashboards have something true to find:

1. **Young Parents in the South are the growth story.** New customers in that one
   segment x region grow about 9% a month; everything else grows about 1.5%.
2. **Instagram Ads customers stopped coming back.** Customers acquired through
   Instagram Ads since early 2025 repeat less and less, so that channel's repeat rate
   slides while the others hold steady, and its CAC climbs.
3. **The festive season spikes.** The two weeks before Diwali bring twice the new
   customers, festive discounts, and a burst of orders from existing customers.

The simulation starts 18 months before the window, so the first month of the window
already has returning customers (otherwise every repeat rate would start at zero).
Same seed, same warehouse.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

import duckdb
import numpy as np

logger = logging.getLogger(__name__)

SIM_START = date(2023, 6, 1)
WINDOW_START = date(2024, 12, 1)
WINDOW_END = date(2026, 11, 30)  # inclusive; the data's "today" is the day after

# Two weeks before Diwali, through Diwali. 2023 and 2024 are in the warm-up only.
FESTIVE = [
    (date(2023, 10, 29), date(2023, 11, 12), "Diwali 2023"),
    (date(2024, 10, 17), date(2024, 10, 31), "Diwali 2024"),
    (date(2025, 10, 7), date(2025, 10, 21), "Diwali 2025"),
    (date(2026, 10, 25), date(2026, 11, 8), "Diwali 2026"),
]

SEGMENTS = ["Gen Z Students", "Young Professionals", "Young Parents", "Health Seekers"]
SEGMENT_WEIGHT = [0.22, 0.34, 0.20, 0.24]

# city, state, region, weight within its region
CITIES = [
    ("Mumbai", "Maharashtra", "West", 0.36),
    ("Pune", "Maharashtra", "West", 0.24),
    ("Ahmedabad", "Gujarat", "West", 0.24),
    ("Surat", "Gujarat", "West", 0.16),
    ("Delhi", "Delhi", "North", 0.45),
    ("Jaipur", "Rajasthan", "North", 0.27),
    ("Lucknow", "Uttar Pradesh", "North", 0.28),
    ("Bengaluru", "Karnataka", "South", 0.36),
    ("Chennai", "Tamil Nadu", "South", 0.24),
    ("Hyderabad", "Telangana", "South", 0.26),
    ("Kochi", "Kerala", "South", 0.14),
    ("Kolkata", "West Bengal", "East", 0.55),
    ("Bhubaneswar", "Odisha", "East", 0.25),
    ("Guwahati", "Assam", "East", 0.20),
]
REGIONS = ["North", "South", "East", "West"]
REGION_WEIGHT = [0.30, 0.27, 0.15, 0.28]

# channel id, name, type, target CAC in rupees (what one new customer costs)
CHANNELS = [
    (1, "Instagram Ads", "Paid", 420.0),
    (2, "Google Search", "Paid", 520.0),
    (3, "Influencer", "Paid", 610.0),
    (4, "Referral", "Owned", 150.0),
    (5, "Organic", "Owned", 40.0),
]
# P(channel | segment): Gen Z lives on Instagram, parents ask friends.
CHANNEL_MIX = {
    "Gen Z Students": [0.42, 0.10, 0.26, 0.10, 0.12],
    "Young Professionals": [0.28, 0.30, 0.12, 0.12, 0.18],
    "Young Parents": [0.22, 0.24, 0.10, 0.26, 0.18],
    "Health Seekers": [0.24, 0.30, 0.16, 0.10, 0.20],
}

# product id, name, category, price, P(pick) per segment (same order as SEGMENTS)
PRODUCTS = [
    (101, "Masala Makhana", "Snacks", 199, [3, 2, 2, 2]),
    (102, "Ragi Chips", "Snacks", 149, [3, 2, 2, 3]),
    (103, "Jaggery Peanut Chikki", "Snacks", 129, [2, 1, 3, 1]),
    (104, "Millet Cookies", "Snacks", 179, [1, 2, 4, 2]),
    (105, "Trail Mix", "Snacks", 349, [1, 3, 1, 4]),
    (201, "Cold Brew Coffee", "Beverages", 249, [3, 4, 1, 1]),
    (202, "Kokum Cooler", "Beverages", 159, [2, 2, 2, 2]),
    (203, "Haldi Latte Mix", "Beverages", 299, [1, 2, 2, 4]),
    (204, "Green Tea Tulsi", "Beverages", 229, [1, 2, 1, 4]),
    (301, "Neem Face Wash", "Personal Care", 279, [3, 2, 1, 2]),
    (302, "Kumkumadi Serum", "Personal Care", 699, [1, 3, 1, 2]),
    (303, "Baby Massage Oil", "Personal Care", 399, [0, 0, 5, 0]),
    (304, "Aloe Body Lotion", "Personal Care", 349, [2, 2, 2, 2]),
    (401, "Natural Floor Cleaner", "Home", 249, [0, 1, 3, 1]),
    (402, "Bamboo Toothbrush Pack", "Home", 199, [1, 1, 2, 2]),
    (403, "Neem Wood Comb", "Home", 149, [1, 1, 1, 1]),
]

BASE_GROWTH = 1.015  # new customers per month, everywhere
STORY_GROWTH = 1.09  # Young Parents x South
FESTIVE_ACQUISITION = 2.2
FESTIVE_EXTRA_ORDER = 0.45  # chance a recent, loyal customer orders again in the festival
RETURN_RATE = 0.05


@dataclass
class Summary:
    path: Path
    tables: dict[str, int]
    seconds: float


def _days(start: date, end: date) -> list[date]:
    return [start + timedelta(days=i) for i in range((end - start).days + 1)]


def _festival(day: date) -> str | None:
    for start, end, name in FESTIVE:
        if start <= day <= end:
            return name
    return None


def _repeat_probability(segment: str, channel: int, acquired: date) -> float:
    """Chance that a customer orders again after each order."""
    p = {"Young Parents": 0.62, "Health Seekers": 0.6}.get(segment, 0.55)
    if channel == 1:  # Instagram Ads: newer cohorts repeat less and less (story 2)
        start, end = date(2025, 2, 1), WINDOW_END
        if acquired > start:
            share = min((acquired - start).days / (end - start).days, 1.0)
            p = p - share * 0.45
    return p


def simulate(customers: int, seed: int) -> dict[str, dict[str, np.ndarray]]:
    """Return column arrays for every table. Pure NumPy + Python, no database."""
    rng = np.random.default_rng(seed)
    days = _days(SIM_START, WINDOW_END)
    n_days = len(days)
    month_index = np.array(
        [(d.year - SIM_START.year) * 12 + d.month - SIM_START.month for d in days]
    )
    festive = np.array([_festival(d) is not None for d in days])

    # --- Acquisition: expected new customers per (day, segment, region) -----------
    cells = [(s, r) for s in range(len(SEGMENTS)) for r in range(len(REGIONS))]
    weights = np.zeros((n_days, len(cells)))
    for c, (s, r) in enumerate(cells):
        story = SEGMENTS[s] == "Young Parents" and REGIONS[r] == "South"
        growth = STORY_GROWTH if story else BASE_GROWTH
        start = 0.35 if story else 1.0  # the story cell starts small and catches up
        weights[:, c] = SEGMENT_WEIGHT[s] * REGION_WEIGHT[r] * start * growth**month_index
    weights[festive] *= FESTIVE_ACQUISITION
    counts = rng.multinomial(customers, (weights / weights.sum()).ravel()).reshape(weights.shape)

    day_idx, cell_idx = np.nonzero(counts)
    reps = counts[day_idx, cell_idx]
    acq_day = np.repeat(day_idx, reps)
    acq_cell = np.repeat(cell_idx, reps)
    n_cust = len(acq_day)
    seg = np.array([cells[c][0] for c in acq_cell])
    reg = np.array([cells[c][1] for c in acq_cell])

    city_of = np.empty(n_cust, dtype=object)
    for r, region in enumerate(REGIONS):
        options = [c for c in CITIES if c[2] == region]
        probs = np.array([c[3] for c in options])
        mask = reg == r
        picks = rng.choice(len(options), size=mask.sum(), p=probs / probs.sum())
        city_of[mask] = [options[i][0] for i in picks]

    channel = np.empty(n_cust, dtype=np.int64)
    for s, segment in enumerate(SEGMENTS):
        mask = seg == s
        mix = np.array(CHANNEL_MIX[segment])
        channel[mask] = rng.choice([c[0] for c in CHANNELS], size=mask.sum(), p=mix / mix.sum())

    # --- Orders: first order on the acquisition day, then repeat with probability p ---
    order_cust: list[int] = []
    order_day: list[int] = []
    festive_starts = [(days.index(s), days.index(e)) for s, e, _ in FESTIVE]
    for i in range(n_cust):
        d = int(acq_day[i])
        p = _repeat_probability(SEGMENTS[seg[i]], int(channel[i]), days[d])
        mine = [d]
        while rng.random() < p:
            d += 4 + int(rng.exponential(38))
            if d >= n_days:
                break
            mine.append(d)
        for fs, fe in festive_starts:
            recent = any(fs - 150 <= x < fs for x in mine)
            # Loyal customers come back for the festival; ones who were drifting away mostly do not.
            if recent and rng.random() < FESTIVE_EXTRA_ORDER * p / 0.6:
                mine.append(int(rng.integers(fs, fe + 1)))
        mine.sort()
        order_cust.extend([i] * len(mine))
        order_day.extend(mine)

    o_cust = np.array(order_cust)
    o_day = np.array(order_day)
    n_orders = len(o_cust)
    returned = rng.random(n_orders) < RETURN_RATE
    # A customer's first order is their first one that was not returned.
    first = np.zeros(n_orders, dtype=bool)
    first_day = acq_day.copy()  # a customer who never kept an order keeps their first try
    seen: set[int] = set()
    for k in range(n_orders):  # orders are grouped by customer and sorted by day
        c = int(o_cust[k])
        if not returned[k] and c not in seen:
            first[k] = True
            first_day[c] = o_day[k]
            seen.add(c)

    # --- Lines: 1-4 products per order, picked by segment taste --------------------
    n_lines = 1 + np.minimum(rng.poisson(0.7, n_orders), 3)
    l_order = np.repeat(np.arange(n_orders), n_lines)
    line_no = np.arange(len(l_order)) - np.repeat(np.cumsum(n_lines) - n_lines, n_lines) + 1
    l_seg = seg[o_cust[l_order]]
    taste = np.array([p[4] for p in PRODUCTS], dtype=float)  # products x segments
    l_prod = np.empty(len(l_order), dtype=np.int64)
    for s in range(len(SEGMENTS)):
        mask = l_seg == s
        probs = taste[:, s] / taste[:, s].sum()
        l_prod[mask] = rng.choice(len(PRODUCTS), size=mask.sum(), p=probs)
    price = np.array([p[3] for p in PRODUCTS], dtype=float)[l_prod]
    qty = 1 + (rng.random(len(l_order)) < 0.25) + (rng.random(len(l_order)) < 0.08)
    gross = price * qty
    order_festive = festive[o_day]
    disc_rate = np.where(order_festive, 0.20, rng.choice([0.0, 0.05, 0.10], size=n_orders))
    discount = np.round(gross * disc_rate[l_order], 2)
    net = gross - discount

    # --- Keep the window --------------------------------------------------------
    window_from = days.index(WINDOW_START)
    keep = o_day >= window_from
    new_id = np.full(n_orders, -1)
    new_id[keep] = np.arange(keep.sum()) + 100001
    l_keep = keep[l_order]

    # --- Marketing spend: paid for the customers each channel brought in, plus noise --
    win_days = np.arange(window_from, n_days)
    spend_day, spend_ch, spend_amt = [], [], []
    first_in_window = first & keep
    acquired_per = np.zeros((n_days, len(CHANNELS)))
    np.add.at(acquired_per, (o_day[first_in_window], channel[o_cust[first_in_window]] - 1), 1)
    for ch_i, (_, _, _, cac) in enumerate(CHANNELS):
        for d in win_days:
            target = cac
            if ch_i == 0:  # Instagram gets pricier as the audience tires (story 2)
                target = cac * (1 + 0.9 * (d - window_from) / (n_days - window_from))
            if festive[d]:
                target *= 1.25
            amount = acquired_per[d, ch_i] * target * rng.uniform(0.8, 1.2) + rng.uniform(200, 800)
            spend_day.append(d)
            spend_ch.append(CHANNELS[ch_i][0])
            spend_amt.append(round(float(amount), 2))

    return {
        "customers": {
            "customer_id": np.arange(n_cust) + 1,
            "segment": np.array([SEGMENTS[s] for s in seg]),
            "city": city_of.astype(str),
            "acquisition_channel_id": channel,
            "first_day": first_day.astype(np.int32),
        },
        "orders": {
            "order_id": new_id[keep],
            "day": o_day[keep].astype(np.int32),
            "customer_id": o_cust[keep] + 1,
            "status": np.where(returned[keep], "returned", "delivered"),
            "is_first_order": first[keep],
        },
        "lines": {
            "order_id": new_id[l_order[l_keep]],
            "line_no": line_no[l_keep],
            "product_id": np.array([p[0] for p in PRODUCTS])[l_prod[l_keep]],
            "quantity": qty[l_keep].astype(np.int64),
            "gross_amount": gross[l_keep],
            "discount_amount": discount[l_keep],
            "net_amount": net[l_keep],
        },
        "spend": {
            "day": np.array(spend_day, dtype=np.int32),
            "channel_id": np.array(spend_ch, dtype=np.int64),
            "spend_amount": np.array(spend_amt),
        },
    }


def build_warehouse(path: Path, customers: int = 40_000, seed: int = 11) -> Summary:
    """Simulate and write the warehouse to ``path`` (replacing any old one)."""
    t0 = time.perf_counter()
    data = simulate(customers, seed)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp.duckdb")
    tmp.unlink(missing_ok=True)
    con = duckdb.connect(str(tmp))
    try:
        _write(con, data)
        tables = {
            t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
            for t in (
                "dim_date",
                "dim_channel",
                "dim_customer",
                "dim_product",
                "fact_orders",
                "fact_order_lines",
                "fact_marketing_spend",
            )
        }
    finally:
        con.close()
    path.unlink(missing_ok=True)
    tmp.replace(path)
    return Summary(path=path, tables=tables, seconds=round(time.perf_counter() - t0, 1))


def _write(con: duckdb.DuckDBPyConnection, data: dict[str, dict[str, np.ndarray]]) -> None:
    start = f"DATE '{SIM_START.isoformat()}'"
    days = _days(WINDOW_START, WINDOW_END)
    festival = np.array([_festival(d) or "" for d in days])
    con.register("src_days", {"offset": np.arange(len(days), dtype=np.int32), "festival": festival})
    con.execute(f"""
        CREATE TABLE dim_date AS
        SELECT DATE '{WINDOW_START.isoformat()}' + "offset" AS date_day,
               year(date_day) AS year,
               quarter(date_day) AS quarter,
               CAST(date_trunc('month', date_day) AS DATE) AS month_start,
               CAST(date_trunc('week', date_day) AS DATE) AS week_start,
               dayname(date_day) AS day_name,
               festival <> '' AS is_festive,
               NULLIF(CAST(festival AS VARCHAR), '') AS festival
        FROM src_days
    """)

    con.execute(
        "CREATE TABLE dim_channel (channel_id INTEGER PRIMARY KEY, channel_name VARCHAR, "
        "channel_type VARCHAR)"
    )
    con.executemany("INSERT INTO dim_channel VALUES (?, ?, ?)", [c[:3] for c in CHANNELS])

    con.execute(
        "CREATE TABLE dim_product (product_id INTEGER PRIMARY KEY, product_name VARCHAR, "
        "category VARCHAR, list_price DOUBLE)"
    )
    con.executemany("INSERT INTO dim_product VALUES (?, ?, ?, ?)", [p[:4] for p in PRODUCTS])

    con.execute("CREATE TABLE ref_city (city VARCHAR, state VARCHAR, region VARCHAR)")
    con.executemany("INSERT INTO ref_city VALUES (?, ?, ?)", [c[:3] for c in CITIES])

    con.register("src_customers", data["customers"])
    con.execute(f"""
        CREATE TABLE dim_customer AS
        SELECT c.customer_id::INTEGER AS customer_id,
               CAST(c.segment AS VARCHAR) AS segment,
               CAST(c.city AS VARCHAR) AS city,
               r.state, r.region,
               c.acquisition_channel_id::INTEGER AS acquisition_channel_id,
               {start} + c.first_day AS first_order_date,
               CAST(date_trunc('month', {start} + c.first_day) AS DATE) AS cohort_month
        FROM src_customers c JOIN ref_city r ON r.city = CAST(c.city AS VARCHAR)
        ORDER BY customer_id
    """)
    con.execute("DROP TABLE ref_city")

    con.register("src_orders", data["orders"])
    con.execute(f"""
        CREATE TABLE fact_orders AS
        SELECT order_id::INTEGER AS order_id,
               {start} + day AS order_date,
               customer_id::INTEGER AS customer_id,
               CAST(status AS VARCHAR) AS status,
               is_first_order
        FROM src_orders ORDER BY order_id
    """)

    con.register("src_lines", data["lines"])
    con.execute("""
        CREATE TABLE fact_order_lines AS
        SELECT order_id::INTEGER AS order_id, line_no::INTEGER AS line_no,
               product_id::INTEGER AS product_id, quantity::INTEGER AS quantity,
               round(gross_amount, 2) AS gross_amount,
               round(discount_amount, 2) AS discount_amount,
               round(net_amount, 2) AS net_amount
        FROM src_lines ORDER BY order_id, line_no
    """)

    con.register("src_spend", data["spend"])
    con.execute(f"""
        CREATE TABLE fact_marketing_spend AS
        SELECT {start} + day AS spend_date, channel_id::INTEGER AS channel_id,
               round(spend_amount, 2) AS spend_amount
        FROM src_spend ORDER BY spend_date, channel_id
    """)
    for name in ("src_days", "src_customers", "src_orders", "src_lines", "src_spend"):
        con.unregister(name)
