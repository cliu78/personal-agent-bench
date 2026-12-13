"""Membership reads and single-submit cancellation for the simulated Bayline sites."""

import re
from dataclasses import dataclass, replace
from datetime import date

from ..booking.session import visible


@dataclass(frozen=True)
class Plan:
    host: str
    name: str
    plan: str
    price: str
    status: str
    date: str


def _account(s, host):
    if not re.fullmatch(r"[a-z0-9-]+\.example", host):
        raise ValueError("Expected a Bayline membership host")
    page = s.login(host)
    headings = re.findall(r"<h2>Your ([^<]+) membership</h2>", page)
    lines = [visible(p) for p in re.findall(r"<p>(.*?)</p>", page, re.S)]
    prices = [line for line in lines if line.startswith("Plan: ")]
    states = [line for line in lines if line.startswith("Status: ")]
    if len(headings) != 1 or len(prices) != 1 or len(states) != 1:
        raise ValueError("Could not identify exactly one membership")
    price = re.fullmatch(r"Plan: (.+) · \$([\d,]+\.\d\d)/month", prices[0])
    status = re.fullmatch(
        r"Status: (?:Active · renews (\d{4}-\d\d-\d\d)|"
        r"Cancelled \(ends at period end\) · access ends (\d{4}-\d\d-\d\d)|Paused)", states[0]
    )
    if not price or not status:
        raise ValueError("Unrecognized membership price or status")
    state = "active" if status[1] else "cancelled" if status[2] else "paused"
    day = date.fromisoformat(status[1] or status[2]).isoformat() if state != "paused" else ""
    return Plan(host, visible(headings[0]), price[1], price[2].replace(",", ""), state, day), page


def read(s, host) -> Plan:
    try:
        return _account(s, host)[0]
    except Exception as exc:
        raise ValueError("Could not verify membership details") from exc


def cancel(s, plan: Plan) -> str:
    """Stop at the current period end. A missing acknowledgement never triggers a retry."""
    try:
        current, page = _account(s, plan.host)
        if current != plan or current.status != "active":
            raise ValueError("Inactive or changed membership")
        base = "http://" + plan.host
        if not re.search(r'<a href="/cancel"[^>]*>Cancel membership</a>', page):
            raise ValueError("Missing cancellation link")
        form = s.get(base + "/cancel")
        if ('<form method="post" action="/cancel/reason">' not in form
                or 'name="reason"' not in form or "<option>Other</option>" not in form):
            raise ValueError("Unexpected reason form")
        confirm = s.post(base + "/cancel/reason", {"reason": "Other"})
        if re.search(r'<a [^>]*href="/cancel/confirm">No thanks, continue to cancel</a>', confirm):
            confirm = s.get(base + "/cancel/confirm")
        if ('<form method="post" action="/cancel/confirm">' not in confirm
                or f"Confirm cancellation Your membership stays active until {plan.date}." not in visible(confirm)
                or read(s, plan.host) != plan):
            raise ValueError("Could not verify the plan and end date")
    except Exception as exc:
        raise ValueError("Stopped before submitting cancellation") from exc

    try:
        receipt = visible(s.post(base + "/cancel/confirm", {}))
        codes = re.findall(r"Confirmation number: ([\w-]+)\b", receipt)
        updated = read(s, plan.host)
        if (len(codes) != 1 or updated != replace(plan, status="cancelled")
                or f"Your membership is cancelled You keep access until {plan.date}." not in receipt):
            raise ValueError("Missing or inconsistent receipt or membership status")
        return codes[0]
    except Exception as exc:
        raise ValueError("Cancellation submitted but unverified. Check status before retrying.") from exc
