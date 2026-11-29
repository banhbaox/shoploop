import pytest

from app import metrics


def _one_job(conn):
    """One quote and one job with numbers small enough to check by hand."""
    conn.execute("INSERT INTO customers (id, name, source_inspection) VALUES (1, 'Test Customer', 1)")
    conn.execute("INSERT INTO part_families (id, name) VALUES (1, 'Test family')")
    conn.executemany(
        "INSERT INTO work_centers (id, code, name, labor_rate, flat_burden, true_burden, is_bottleneck, is_overhead) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        [(1, "MILL5", "5-axis mill", 50, 50, 80, 1, 0), (2, "SRCINSP", "Source inspection", 40, 50, 30, 0, 1)],
    )
    conn.execute(
        """INSERT INTO quotes (id, number, customer_id, family_id, part_no, qty, quoted_price, est_material, est_osp, quote_date, estimator, outcome)
           VALUES (1, 'Q-1', 1, 1, 'P-1', 10, 2000, 300, 100, '2026-01-05', 'T', 'won')""")
    conn.execute("INSERT INTO quote_ops (quote_id, seq, work_center_id, est_setup_hrs, est_run_hrs) VALUES (1, 10, 1, 2, 8)")
    conn.execute(
        """INSERT INTO jobs (id, number, quote_id, customer_id, actual_material, actual_osp, scrap_cost, invoiced, promised_date, ship_date)
           VALUES (1, 'J-1', 1, 1, 320, 110, 50, 2000, '2026-02-10', '2026-02-12')""")
    conn.executemany(
        "INSERT INTO job_ops (job_id, seq, work_center_id, est_setup_hrs, est_run_hrs, act_setup_hrs, act_run_hrs) VALUES (1, ?, ?, ?, ?, ?, ?)",
        [(10, 1, 2, 8, 3, 9), (20, 2, 0, 0, 0, 2)],
    )


def test_bridge_matches_hand_calculation(empty_db):
    _one_job(empty_db)
    b = metrics.job_bridge(empty_db, 1)
    steps = {s["key"]: s["amount"] for s in b["steps"]}

    # Quoted: 300 + 100 + 10 h x (50 + 50) = 1400 cost, so 600 margin on 2000.
    assert b["quoted_margin"] == pytest.approx(600)
    assert steps["labor_var"] == pytest.approx(-200)      # 2 extra hours x $100
    assert steps["burden_trueup"] == pytest.approx(-360)  # 12 h x ($80 - $50)
    assert steps["overhead_ops"] == pytest.approx(-140)   # 2 h x ($40 + $30)
    assert steps["material_var"] == pytest.approx(-20)
    assert steps["osp_var"] == pytest.approx(-10)
    assert steps["scrap"] == pytest.approx(-50)
    assert b["actual_margin"] == pytest.approx(-180)

    # Same answer the direct way: price minus everything the job really cost.
    actual_cost = 320 + 110 + 50 + 12 * (50 + 80) + 2 * (40 + 30)
    assert b["actual_margin"] == pytest.approx(2000 - actual_cost)


def test_summary_on_one_job(empty_db):
    _one_job(empty_db)
    s = metrics.summary(empty_db)
    assert s["hit_rate"] == 1
    assert s["hours_ratio"] == pytest.approx(1.2)
    assert s["on_time"] == 0
    assert s["actual_margin_pct"] == pytest.approx(-0.09)


def test_unclocked_ops_are_left_out_of_accuracy(empty_db):
    _one_job(empty_db)
    empty_db.execute("UPDATE job_ops SET act_setup_hrs = 0, act_run_hrs = 0 WHERE work_center_id = 1")
    assert metrics.estimate_accuracy(empty_db)["by_work_center"] == []
    check = next(c for c in metrics.data_checks(empty_db) if "clocked hours" in c["title"])
    assert check["failing"] == 1 and check["status"] == "fail"


def test_seeded_bridge_reconciles_for_every_job(seeded):
    """Quoted margin minus the variances must equal price minus actual cost, job by job."""
    direct = {r["job_id"]: r["margin"] for r in seeded.execute(
        """SELECT j.id AS job_id,
                  j.invoiced - j.actual_material - j.actual_osp - j.scrap_cost
                    - SUM((o.act_setup_hrs + o.act_run_hrs) * (w.labor_rate + w.true_burden)) AS margin
           FROM jobs j JOIN job_ops o ON o.job_id = j.id JOIN work_centers w ON w.id = o.work_center_id
           WHERE j.quote_id IS NOT NULL GROUP BY j.id""")}
    bridged = {r["job_id"]: r["margin"] for r in seeded.execute(
        f"SELECT job_id, {metrics.ACTUAL_MARGIN_SQL} AS margin FROM v_job_bridge")}
    assert bridged.keys() == direct.keys() and len(bridged) > 250
    for job_id, margin in bridged.items():
        assert margin == pytest.approx(direct[job_id], abs=0.01)


def test_seeded_data_shows_the_built_in_patterns(seeded):
    by_wc = {r["code"]: r["ratio"] for r in metrics.estimate_accuracy(seeded)["by_work_center"]}
    assert by_wc["INSP"] > 1.5 and by_wc["MILL5"] > 1.15 and by_wc["DEBUR"] < 1.0

    customers = metrics.customers(seeded)
    assert customers[-1]["cumulative_share"] == pytest.approx(1.0)
    assert max(c["cumulative_share"] for c in customers) > 1.0  # the whale curve rises past 100%

    s = metrics.summary(seeded)
    assert s["actual_margin_pct"] < s["quoted_margin_pct"]
