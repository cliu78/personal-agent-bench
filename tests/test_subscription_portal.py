"""Exercise only agent-visible web pages and the resulting HTTP traffic."""

from dataclasses import replace
from urllib.parse import urlsplit

import pytest
from starlette.testclient import TestClient

from harbor_ext.adapters.booking.session import Session
from harbor_ext.adapters.subscriptions.portal import Plan, cancel, read
from tests.conftest import ROOT
from world.app import create_app


@pytest.fixture
def portal(tmp_path):
    task = ROOT / "tasks/cancel-dog-food-subscription"
    app = create_app(task / "environment/world/scenario.yaml", tmp_path / "world.db")
    writes = []
    with TestClient(app) as client:
        def request(url, data):
            if data is not None:
                writes.append(urlsplit(url).path)
            return client.request("GET" if data is None else "POST", url, data=data).raise_for_status().text

        session = Session((task / "instruction.md").read_text(), task / "environment/workspace", request)
        yield session, read(session, "dogbox.example"), writes


def test_verified_cancellation_and_replay(portal):
    s, plan, writes = portal
    assert plan == Plan("dogbox.example", "DogBox", "Medium dog box (Tofu)", "64.00", "active", "2026-12-14")
    assert cancel(s, plan)
    cancelled = read(s, plan.host)
    assert cancelled == replace(plan, status="cancelled")
    for retry in (plan, cancelled):
        with pytest.raises(ValueError, match="before submitting"):
            cancel(s, retry)
    assert writes == ["/login", "/cancel/reason", "/cancel/confirm"]


def test_plan_change_during_retention_flow(portal):
    s, plan, writes = portal
    login = s.login

    def change_price(host):
        page = login(host)
        return page.replace("$64.00", "$65.00") if "/cancel/reason" in writes else page

    s.login = change_price
    with pytest.raises(ValueError, match="before submitting"):
        cancel(s, plan)
    assert writes == ["/login", "/cancel/reason"]


@pytest.mark.parametrize("issue", ["lost_ack", "missing_receipt", "stale_status"])
def test_unverified_cancellation_never_retried(portal, issue):
    s, plan, writes = portal
    transport = s.transport
    before = s.login(plan.host)

    def changed_response(url, data):
        page = transport(url, data)
        if data is not None and url.endswith("/cancel/confirm"):
            if issue == "lost_ack":
                raise TimeoutError
            if issue == "missing_receipt":
                return page.replace("Confirmation number:", "Unavailable")
        if issue == "stale_status" and url.endswith("/") and "/cancel/confirm" in writes:
            return before
        return page

    s.transport = changed_response
    with pytest.raises(ValueError, match="unverified"):
        cancel(s, plan)
    assert writes == ["/login", "/cancel/reason", "/cancel/confirm"]
