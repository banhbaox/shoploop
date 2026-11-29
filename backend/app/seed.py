"""Generates a synthetic job shop: two years of quotes, jobs and clocked labor.

Nothing here comes from a real company. Customer names, part numbers, rates and
hours are invented, and the generator is seeded so every run gives the same data.

The data has known patterns built in, so the analysis has something to find:
  - 5-axis milling and inspection run longer than quoted; deburr runs shorter.
  - One flat burden rate is used for quoting, but work centers differ in what
    they really cost.
  - Some customers need source inspection and order in small lots.
  - The chance of winning a quote falls as the price rises above standard cost.
  - A few records are deliberately incomplete (unlinked jobs, unclocked ops).
"""
from __future__ import annotations

import math
import os
import random
import sqlite3
from datetime import date, timedelta


SEED = 20261031
START = date(2024, 11, 1)
END = date(2026, 10, 31)
N_QUOTES = 640
FLAT_BURDEN = 50.0

# The demo sign-ins. Local demo only: change the password with SHOPLOOP_DEMO_PASSWORD.
DEMO_PASSWORD = os.environ.get("SHOPLOOP_DEMO_PASSWORD", "shoploop-demo")
DEMO_USERS = [
    ("estimator@shoploop.test", "Dana Reyes", "estimator"),
    ("manager@shoploop.test", "Sam Okafor", "manager"),
]

# code, name, labor rate, true burden, bottleneck, overhead, hours bias (actual / estimate)
WORK_CENTERS = [
    ("SAW", "Saw", 32, 24, 0, 0, 1.00),
    ("MILL3", "3-axis mill", 42, 44, 0, 0, 1.10),
    ("MILL5", "5-axis mill", 48, 74, 1, 0, 1.25),
    ("LATHE", "CNC lathe", 40, 46, 0, 0, 1.04),
    ("DEBUR", "Deburr", 28, 22, 0, 0, 0.90),
    ("INSP", "Inspection", 38, 34, 0, 0, 1.70),
    ("STOCK", "Material pull", 26, 24, 0, 1, 1.0),
    ("SRCINSP", "Source inspection", 38, 34, 0, 1, 1.0),
    ("DOCS", "First article and paperwork", 36, 30, 0, 1, 1.0),
]

# family: routing as (work center, setup hrs, run hrs per part), material $ per part,
# chance of outside processing, chance a job scraps parts
FAMILIES = {
    "5-axis housings": dict(route=[("SAW", 0.3, 0.05), ("MILL5", 5.0, 0.90), ("DEBUR", 0.2, 0.15), ("INSP", 1.0, 0.10)], material=85, osp=0.7, scrap=0.22),
    "Manifolds": dict(route=[("SAW", 0.3, 0.05), ("MILL3", 2.5, 0.40), ("MILL5", 3.5, 0.55), ("DEBUR", 0.3, 0.20), ("INSP", 1.0, 0.12)], material=60, osp=0.6, scrap=0.16),
    "Brackets and fittings": dict(route=[("SAW", 0.2, 0.03), ("MILL3", 2.0, 0.30), ("DEBUR", 0.2, 0.08), ("INSP", 0.5, 0.04)], material=18, osp=0.5, scrap=0.08),
    "Turned fittings": dict(route=[("SAW", 0.2, 0.02), ("LATHE", 1.5, 0.18), ("DEBUR", 0.1, 0.05), ("INSP", 0.5, 0.03)], material=12, osp=0.4, scrap=0.06),
    "Plates and covers": dict(route=[("SAW", 0.2, 0.04), ("MILL3", 1.2, 0.20), ("DEBUR", 0.2, 0.06), ("INSP", 0.4, 0.03)], material=22, osp=0.3, scrap=0.05),
}

# name, source inspection, terms, share of quotes, typical lot size, price sensitivity, family weights
CUSTOMERS = [
    ("Altair Flight Systems", 1, 60, 0.20, 8, 0.3, [5, 3, 1, 0, 1]),
    ("Kestrel Dynamics", 0, 30, 0.17, 60, -0.2, [1, 1, 5, 2, 3]),
    ("Meridian Actuation", 0, 45, 0.14, 40, 0.0, [0, 1, 2, 6, 1]),
    ("Ridgeline Aerostructures", 1, 60, 0.13, 12, 0.4, [3, 4, 2, 0, 1]),
    ("Corvid Space", 0, 30, 0.11, 6, -0.5, [4, 3, 1, 1, 1]),
    ("Halcyon Controls", 0, 30, 0.10, 80, 0.1, [0, 1, 4, 3, 4]),
    ("Tern Hydraulics", 1, 45, 0.08, 25, 0.2, [1, 4, 2, 4, 0]),
    ("Bluewater Avionics", 0, 30, 0.07, 30, -0.1, [1, 0, 3, 1, 5]),
]

PREFIX = {"5-axis housings": "HS", "Manifolds": "MF", "Brackets and fittings": "BR", "Turned fittings": "TF", "Plates and covers": "PL"}
ESTIMATORS = ["D. Reyes", "M. Lindqvist", "P. Tanaka"]
LOST_REASONS = ["Price", "Price", "Price", "Lead time", "No response"]


def _noise(rng: random.Random, sigma: float) -> float:
    return math.exp(rng.gauss(0, sigma))


def seed(conn: sqlite3.Connection, hasher=None) -> None:
    """Fill an empty database. `hasher` turns the demo password into a stored hash."""
    if hasher is None:
        from .security import hash_password as hasher  # not available in the browser demo
    rng = random.Random(SEED)
    cur = conn.cursor()

    for email, name, role in DEMO_USERS:
        cur.execute("INSERT INTO users (email, name, role, password_hash) VALUES (?, ?, ?, ?)", (email, name, role, hasher(DEMO_PASSWORD)))

    wc_id, wc_bias = {}, {}
    for code, name, labor, true_burden, bottleneck, overhead, bias in WORK_CENTERS:
        cur.execute(
            "INSERT INTO work_centers (code, name, labor_rate, flat_burden, true_burden, is_bottleneck, is_overhead) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (code, name, labor, FLAT_BURDEN, true_burden, bottleneck, overhead),
        )
        wc_id[code], wc_bias[code] = cur.lastrowid, bias
    wc_rate = {code: labor + FLAT_BURDEN for code, _, labor, *_ in WORK_CENTERS}

    family_names = list(FAMILIES)
    family_id = {}
    for name in family_names:
        cur.execute("INSERT INTO part_families (name) VALUES (?)", (name,))
        family_id[name] = cur.lastrowid

    customer_id = {}
    for name, source_insp, terms, *_ in CUSTOMERS:
        cur.execute("INSERT INTO customers (name, source_inspection, terms_days) VALUES (?, ?, ?)", (name, source_insp, terms))
        customer_id[name] = cur.lastrowid

    span = (END - START).days
    quote_dates = sorted(START + timedelta(days=rng.randrange(span + 1)) for _ in range(N_QUOTES))
    seen_parts: set[str] = set()
    job_seq = 0

    for n, qdate in enumerate(quote_dates, start=1):
        cust = rng.choices(CUSTOMERS, weights=[c[3] for c in CUSTOMERS])[0]
        cname, source_insp, _terms, _share, lot, sensitivity, fam_weights = cust
        fam_name = rng.choices(family_names, weights=fam_weights)[0]
        fam = FAMILIES[fam_name]
        qty = max(1, round(lot * _noise(rng, 0.6)))
        part_no = f"{PREFIX[fam_name]}-{rng.randrange(1000, 1400)}"
        first_run = part_no not in seen_parts

        size = _noise(rng, 0.35)  # how big or complex this part is
        ops = []
        for code, setup, run in fam["route"]:
            ops.append((code, round(setup * _noise(rng, 0.15), 2), round(run * size * qty * _noise(rng, 0.1), 2)))
        est_material = round(fam["material"] * size * qty, 2)
        est_osp = round((35 + 4.0 * qty) * _noise(rng, 0.2), 2) if rng.random() < fam["osp"] else 0.0

        std_cost = est_material + est_osp + sum((s + r) * wc_rate[code] for code, s, r in ops)
        markup = min(0.60, max(0.06, rng.gauss(0.33, 0.09)))
        price = round(std_cost * (1 + markup), 2)
        ratio = price / std_cost
        lead_days = rng.choice([21, 28, 35, 42, 56])

        if rng.random() < 0.06:
            outcome, lost_reason = "no_bid", None
        else:
            p_win = 1 / (1 + math.exp(11 * (ratio - 1.34) + sensitivity))
            if rng.random() < p_win:
                outcome, lost_reason = "won", None
            else:
                outcome = "lost"
                lost_reason = rng.choice(LOST_REASONS) if rng.random() < 0.68 else None

        cur.execute(
            """INSERT INTO quotes (number, customer_id, family_id, part_no, qty, quoted_price, est_material, est_osp,
                                   quote_date, lead_days, estimator, outcome, lost_reason, approval)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'approved')""",
            (f"Q-{10000 + n}", customer_id[cname], family_id[fam_name], part_no, qty, price, est_material, est_osp,
             qdate.isoformat(), lead_days, rng.choice(ESTIMATORS), outcome, lost_reason),
        )
        quote_id = cur.lastrowid
        for seq, (code, s, r) in enumerate(ops, start=1):
            cur.execute("INSERT INTO quote_ops (quote_id, seq, work_center_id, est_setup_hrs, est_run_hrs) VALUES (?, ?, ?, ?, ?)",
                        (quote_id, seq * 10, wc_id[code], s, r))

        if outcome != "won":
            continue
        seen_parts.add(part_no)
        job_seq += 1

        actual_material = round(est_material * rng.gauss(1.04, 0.06), 2)
        actual_osp = round(est_osp * rng.gauss(1.03, 0.05), 2)
        scrap_cost = round(std_cost * rng.uniform(0.03, 0.12), 2) if rng.random() < fam["scrap"] else 0.0
        promised = qdate + timedelta(days=lead_days + 10)
        slip = round(rng.uniform(3, 25)) if rng.random() < 0.27 else -round(rng.uniform(0, 4))
        linked = rng.random() >= 0.04  # a few jobs were never tied back to their quote

        cur.execute(
            """INSERT INTO jobs (number, quote_id, customer_id, actual_material, actual_osp, scrap_cost, invoiced, promised_date, ship_date)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (f"J-{20000 + job_seq}", quote_id if linked else None, customer_id[cname], actual_material, actual_osp, scrap_cost,
             price, promised.isoformat(), (promised + timedelta(days=slip)).isoformat()),
        )
        job_id = cur.lastrowid

        seq = 0
        for code, s, r in ops:
            seq += 10
            repeat_gain = 1.0 if first_run else 0.93  # repeat runs go a little faster
            act_s = round(s * 1.10 * _noise(rng, 0.2), 2)
            act_r = round(r * wc_bias[code] * repeat_gain * _noise(rng, 0.16), 2)
            if rng.random() < 0.025:
                act_s, act_r = 0.0, 0.0  # operator never clocked in
            cur.execute(
                "INSERT INTO job_ops (job_id, seq, work_center_id, est_setup_hrs, est_run_hrs, act_setup_hrs, act_run_hrs) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (job_id, seq, wc_id[code], s, r, act_s, act_r),
            )

        overhead = [("STOCK", round(0.4 * _noise(rng, 0.3), 2))]
        if source_insp:
            overhead.append(("SRCINSP", round((2.0 + 0.03 * qty) * _noise(rng, 0.25), 2)))
        if first_run or source_insp:
            overhead.append(("DOCS", round((3.0 if first_run else 1.2) * _noise(rng, 0.25), 2)))
        for code, hrs in overhead:
            seq += 10
            cur.execute(
                "INSERT INTO job_ops (job_id, seq, work_center_id, est_setup_hrs, est_run_hrs, act_setup_hrs, act_run_hrs) VALUES (?, ?, ?, 0, 0, 0, ?)",
                (job_id, seq, wc_id[code], hrs),
            )

    # A few new quotes waiting in the approval queue, so the page has work in it.
    waiting = [
        ("Altair Flight Systems", "5-axis housings", "HS-3120", 10, 1.22, "Customer asked for a price match on the last order."),
        ("Halcyon Controls", "Plates and covers", "PL-2207", 120, 1.38, None),
        ("Meridian Actuation", "Turned fittings", "TF-1184", 45, 1.52, "New program. They told us lead time matters more than price."),
    ]
    for i, (cname, fam_name, part_no, qty, ratio, note) in enumerate(waiting, start=1):
        fam = FAMILIES[fam_name]
        ops = [(code, setup, round(run * qty, 2)) for code, setup, run in fam["route"]]
        est_material = round(fam["material"] * qty, 2)
        std_cost = est_material + sum((s + r) * wc_rate[code] for code, s, r in ops)
        cur.execute(
            """INSERT INTO quotes (number, customer_id, family_id, part_no, qty, quoted_price, est_material, est_osp, quote_date,
                                   lead_days, estimator, outcome, approval, approval_note, created_by)
               VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?, 35, ?, 'open', 'requested', ?, 1)""",
            (f"Q-{10000 + N_QUOTES + i}", customer_id[cname], family_id[fam_name], part_no, qty, round(std_cost * ratio, 2), est_material,
             END.isoformat(), DEMO_USERS[0][1], note),
        )
        quote_id = cur.lastrowid
        for seq, (code, s, r) in enumerate(ops, start=1):
            cur.execute("INSERT INTO quote_ops (quote_id, seq, work_center_id, est_setup_hrs, est_run_hrs) VALUES (?, ?, ?, ?, ?)",
                        (quote_id, seq * 10, wc_id[code], s, r))
