"""The browser demo answers requests with the same code as the API."""
import json

import pytest

from app import browser


def call(method, path, body=None, token="demo:estimator"):
    out = json.loads(browser.handle(method, path, json.dumps(body) if body is not None else None, token))
    return out["status"], out["data"]


@pytest.fixture(scope="module", autouse=True)
def fresh():
    browser.boot()


def test_needs_a_demo_user():
    assert call("GET", "/summary", token=None)[0] == 401
    assert call("GET", "/summary", token="demo:admin")[0] == 401
    assert call("GET", "/health", token=None) == (200, {"status": "ok", "demo": True, "static": True})
    status, data = call("POST", "/auth/demo", {"role": "manager"}, token=None)
    assert status == 200 and data["token"] == "demo:manager" and data["user"]["role"] == "manager"
    assert call("POST", "/auth/login", {"email": "a", "password": "b"}, token=None)[0] == 401


def test_matches_the_api(client, estimator):
    for path in ["/summary", "/estimate-accuracy", "/customers", "/families", "/jobs", "/hit-rate", "/data-checks", "/reference"]:
        status, data = call("GET", path)
        assert status == 200
        assert data == client.get(f"/api{path}", headers=estimator).json(), path


def test_approval_flow_and_roles():
    ref = call("GET", "/reference")[1]
    wc = {w["code"]: w["id"] for w in ref["work_centers"]}
    est = {"customer_id": ref["customers"][0]["id"], "family_id": ref["families"][0]["id"], "part_no": "T-1", "qty": 10,
           "material": 500, "osp": 0, "ops": [{"work_center_id": wc["MILL3"], "setup_hrs": 2, "run_hrs": 8}]}
    status, priced = call("POST", "/pricing/evaluate", est)
    assert status == 200 and sum(o["best"] for o in priced["options"]) == 1
    assert call("POST", "/pricing/evaluate", est | {"qty": 0})[0] == 422

    status, made = call("POST", "/quotes", est | {"price": priced["best_price"]})
    assert status == 201
    assert call("POST", f"/approvals/{made['id']}", {"decision": "approved"})[0] == 403
    assert call("POST", f"/approvals/{made['id']}", {"decision": "approved"}, token="demo:manager")[0] == 200
    assert call("POST", f"/approvals/{made['id']}", {"decision": "rejected"}, token="demo:manager")[0] == 409
    assert call("GET", "/jobs/999999")[0] == 404
    assert call("GET", "/nope")[0] == 404
