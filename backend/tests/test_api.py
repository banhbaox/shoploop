import pytest

PROTECTED = ["/api/summary", "/api/estimate-accuracy", "/api/customers", "/api/families", "/api/jobs",
             "/api/hit-rate", "/api/data-checks", "/api/reference", "/api/approvals", "/api/auth/me"]


def test_health_is_public(client):
    assert client.get("/api/health").json() == {"status": "ok", "demo": True}


def test_demo_sign_in_only_exists_in_demo_mode(client, monkeypatch):
    r = client.post("/api/auth/demo", json={"role": "manager"})
    assert r.status_code == 200 and r.json()["user"]["role"] == "manager"
    assert client.post("/api/auth/demo", json={"role": "admin"}).status_code == 422
    monkeypatch.setenv("SHOPLOOP_DEMO_MODE", "0")
    assert client.post("/api/auth/demo", json={"role": "manager"}).status_code == 404
    assert client.get("/api/health").json()["demo"] is False


@pytest.mark.parametrize("path", PROTECTED)
def test_everything_else_needs_a_sign_in(client, path):
    assert client.get(path).status_code == 401
    assert client.get(path, headers={"Authorization": "Bearer not-a-real-token"}).status_code == 401


def test_wrong_password_is_refused(client):
    r = client.post("/api/auth/login", json={"email": "manager@shoploop.test", "password": "wrong"})
    assert r.status_code == 401
    r = client.post("/api/auth/login", json={"email": "nobody@shoploop.test", "password": "wrong"})
    assert r.status_code == 401


def test_me_returns_the_signed_in_user(client, estimator):
    me = client.get("/api/auth/me", headers=estimator).json()
    assert me["role"] == "estimator" and "password_hash" not in me


@pytest.mark.parametrize("path", PROTECTED)
def test_protected_pages_load_when_signed_in(client, estimator, path):
    assert client.get(path, headers=estimator).status_code == 200


def test_job_detail_and_missing_job(client, estimator):
    job = client.get("/api/jobs", headers=estimator).json()[0]
    detail = client.get(f"/api/jobs/{job['job_id']}", headers=estimator).json()
    assert detail["actual_margin"] == pytest.approx(job["actual_margin"])
    assert len(detail["steps"]) == 6 and detail["ops"]
    assert client.get("/api/jobs/999999", headers=estimator).status_code == 404


def _estimate(client, headers):
    ref = client.get("/api/reference", headers=headers).json()
    wc = {w["code"]: w["id"] for w in ref["work_centers"]}
    return {
        "customer_id": ref["customers"][0]["id"], "family_id": ref["families"][0]["id"],
        "part_no": "TEST-100", "qty": 20, "material": 800, "osp": 150,
        "ops": [{"work_center_id": wc["MILL5"], "setup_hrs": 4, "run_hrs": 16},
                {"work_center_id": wc["INSP"], "setup_hrs": 1, "run_hrs": 2}],
    }


def test_evaluate_returns_one_best_price(client, estimator):
    out = client.post("/api/pricing/evaluate", json=_estimate(client, estimator), headers=estimator).json()
    assert out["true_cost"] > out["std_cost"]
    assert sum(o["best"] for o in out["options"]) == 1
    assert out["basis"] in ("customer", "shop")


def test_bad_estimates_are_rejected(client, estimator):
    body = _estimate(client, estimator)
    assert client.post("/api/pricing/evaluate", json=body | {"qty": 0}, headers=estimator).status_code == 422
    assert client.post("/api/pricing/evaluate", json=body | {"ops": []}, headers=estimator).status_code == 422
    assert client.post("/api/pricing/evaluate", json=body | {"customer_id": 99999}, headers=estimator).status_code == 422
    bad_op = body | {"ops": [{"work_center_id": 99999, "setup_hrs": 1, "run_hrs": 1}]}
    assert client.post("/api/pricing/evaluate", json=bad_op, headers=estimator).status_code == 422


def test_approval_flow_and_roles(client, estimator, manager):
    body = _estimate(client, estimator) | {"price": 5200, "note": "Rush job for a new program"}
    created = client.post("/api/quotes", json=body, headers=estimator)
    assert created.status_code == 201
    quote_id = created.json()["id"]

    queue = client.get("/api/approvals", headers=manager).json()
    row = next(q for q in queue if q["id"] == quote_id)
    assert row["approval"] == "requested" and row["estimator"] == "Dana Reyes" and 0 < row["p_win"] < 1

    # An estimator cannot approve their own quote.
    r = client.post(f"/api/approvals/{quote_id}", json={"decision": "approved"}, headers=estimator)
    assert r.status_code == 403

    r = client.post(f"/api/approvals/{quote_id}", json={"decision": "approved", "note": "OK at this price"}, headers=manager)
    assert r.status_code == 200 and r.json()["approval"] == "approved"

    # A quote can only be decided once.
    r = client.post(f"/api/approvals/{quote_id}", json={"decision": "rejected"}, headers=manager)
    assert r.status_code == 409
    assert client.post("/api/approvals/999999", json={"decision": "approved"}, headers=manager).status_code == 409
    assert client.post(f"/api/approvals/{quote_id}", json={"decision": "maybe"}, headers=manager).status_code == 422

    row = next(q for q in client.get("/api/approvals", headers=manager).json() if q["id"] == quote_id)
    assert row["approval"] == "approved" and row["decided_by"] == "Sam Okafor"


def test_open_quotes_do_not_change_the_history_numbers(client, estimator):
    before = client.get("/api/summary", headers=estimator).json()["summary"]
    client.post("/api/quotes", json=_estimate(client, estimator) | {"price": 9000}, headers=estimator)
    after = client.get("/api/summary", headers=estimator).json()["summary"]
    assert before == after
