import math
import random

import pytest

from app import pricing


def test_fit_recovers_a_known_curve():
    rng = random.Random(7)
    true_a, true_b = 0.4, -9.0
    points = []
    for _ in range(4000):
        ratio = rng.uniform(1.0, 1.7)
        p = 1 / (1 + math.exp(-(true_a + true_b * (ratio - pricing.CENTER))))
        points.append((ratio, 1 if rng.random() < p else 0))
    a, b = pricing.fit_logistic(points)
    assert a == pytest.approx(true_a, abs=0.15)
    assert b == pytest.approx(true_b, abs=1.0)


def test_fit_survives_a_one_sided_sample():
    a, b = pricing.fit_logistic([(1.2, 1), (1.3, 1), (1.4, 1)])
    assert math.isfinite(a) and math.isfinite(b)
    assert pricing.win_probability((a, b), 1.3) > 0.9


def test_win_probability_falls_as_price_rises(seeded):
    model, basis, n = pricing.model_for(seeded, None)
    assert basis == "shop" and n > 500
    probs = [pricing.win_probability(model, r) for r in (1.1, 1.2, 1.3, 1.4, 1.5)]
    assert probs == sorted(probs, reverse=True)
    assert probs[0] > 0.8 and probs[-1] < 0.3


def test_best_price_has_the_highest_expected_value(seeded):
    out = pricing.price_options(seeded, None, std_cost=10_000, true_cost=11_000)
    best = [o for o in out["options"] if o["best"]]
    assert len(best) == 1
    assert best[0]["expected_value"] == max(o["expected_value"] for o in out["options"])
    assert best[0]["price"] > 11_000  # never recommends selling below true cost
    for o in out["options"]:
        assert o["expected_value"] == pytest.approx(o["p_win"] * (o["price"] - 11_000))


def test_corrected_cost_is_higher_for_five_axis_work(seeded):
    mill5 = seeded.execute("SELECT id FROM work_centers WHERE code = 'MILL5'").fetchone()["id"]
    customer = seeded.execute("SELECT id FROM customers WHERE source_inspection = 1 LIMIT 1").fetchone()["id"]
    family = seeded.execute("SELECT id FROM part_families WHERE name = '5-axis housings'").fetchone()["id"]
    cost = pricing.cost_quote(seeded, customer, family, material=500, osp=0, ops=[{"work_center_id": mill5, "setup_hrs": 4, "run_hrs": 20}])
    assert cost["std_cost"] == pytest.approx(500 + 24 * (48 + 50))
    assert cost["true_cost"] > cost["std_cost"] * 1.3
    assert cost["overhead_ops"] > 0 and cost["expected_scrap"] > 0


def test_unknown_work_center_is_rejected(seeded):
    with pytest.raises(ValueError):
        pricing.cost_quote(seeded, 1, 1, 0, 0, [{"work_center_id": 9999, "setup_hrs": 1, "run_hrs": 1}])
