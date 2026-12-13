"""Recover a cancelled BayAir trip via a free same-month replacement."""

import re
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from .session import visible


@dataclass(frozen=True)
class Flight:
    option: str
    name: str
    departure: datetime
    arrival: datetime
    cost: Decimal
    selected: bool


def _flights(page, year):
    for row in re.findall(r"<tr>(.*?)</tr>", page, re.S):
        cells = re.findall(r"<td>(.*?)</td>", row, re.S)
        if len(cells) != 5:
            continue
        option = re.search(r'name="option" value="([\w-]+)"', cells[0])
        fare = visible(cells[4])
        if not option or not re.fullmatch(r"No charge|\+\$[\d,]+\.\d\d", fare):
            continue
        cost = Decimal(0) if fare == "No charge" else Decimal(fare[2:].replace(",", ""))
        depart, arrive = (
            datetime.strptime(f"{visible(cell)} {year}", "%a %b %d, %I:%M %p %Y")
            for cell in cells[2:4]
        )
        name = visible(cells[1].split("<br>")[0])
        yield Flight(option[1], name, depart, arrive, cost, "checked" in cells[0])


def _refund(s, airline, path, trip):
    # Only a separately refundable, unused seat on the cancelled flight.
    links = []
    for item in re.findall(r"<li>(.*?)</li>", trip, re.S):
        link = re.search(r'href="(/trip/[\w-]+/refund/[\w-]+)"', item)
        if (link and link[1].startswith(path.removesuffix("change")) and
                re.search(r"seat.*cancelled flights are refundable", visible(item), re.I)):
            links.append(link[1])
    if len(links) != 1:
        return ""
    url = airline + links[0]
    form = s.get(url)
    amount = re.search(r"(\$[\d,.]+) back to your original payment method", visible(form))
    if not amount or f'action="{links[0]}"' not in form:
        return " The original seat fee needs review."
    receipt = visible(s.post(url, {}))
    conf = re.search(r"Confirmation number:\s*([\w-]+)", receipt)
    if conf and "Refund requested" in receipt:
        s.note("Verified a separate refund request for the cancelled flight's seat fee.")
        return f" Requested a {amount[1]} seat refund, confirmation {conf[1]}. Refund pending."
    return " I couldn't verify the seat refund request."


def run(s) -> str:
    stamp = re.search(r"\b([A-Z][a-z]+ \d{1,2}, \d{4})\b", s.instruction)
    by = re.search(r"by (?:the )?(\d{1,2})(?:st|nd|rd|th)?\b", s.instruction, re.I)
    cap = re.search(r"under \$([\d,]+(?:\.\d{2})?) extra", s.instruction, re.I)
    if not (stamp and by and cap):
        return "Please clarify your arrival deadline and maximum extra fare. No change made."
    today = datetime.strptime(stamp[1], "%B %d, %Y").date()
    try:
        deadline = today.replace(day=int(by[1]))
    except ValueError:
        return "Please confirm which month you mean. No change made."
    limit = Decimal(cap[1].replace(",", ""))

    airline = "http://bayair.example"
    trips = s.login("bayair.example").split("<h3>")[1:]
    cancelled = [t for t in trips if "Cancelled by BayAir" in visible(t)]
    if len(cancelled) != 1:
        return "I couldn't identify a unique cancelled BayAir trip. No change made."
    trip = cancelled[0]
    path = re.search(r'href="(/trip/[\w-]+/change)"', trip)
    record = re.search(r"Confirmation ([\w-]+)", visible(trip))
    route = re.search(r"\b[A-Z]{3} to [A-Z]{3}\b", visible(trip))
    if not path or not record or not route or not any(
        re.search(r"From:\s*[^<>]*<[^<>@]+@bayair\.example>", m, re.I)
        and record[1] in m and route[0] in m and "cancelled" in m.lower() for m in s.mail("personal", "flight|cancel|rebook")
    ):
        return "I couldn't match the airline cancellation to BayMail. No change made."
    url = airline + path[1]
    options = list(_flights(s.get(url), today.year))
    on_time = [f for f in options if today <= f.departure.date() <= f.arrival.date() <= deadline]
    s.note(f"Compared arrival dates. {len(on_time)} of {len(options)} options meet the deadline.")
    if any(f.selected for f in on_time):
        return "Your current BayAir replacement already arrives on time. I left it unchanged."
    eligible = [f for f in on_time if f.cost < limit]
    if not eligible:
        return "No on-time option met the extra fare limit. I left the itinerary unchanged."
    choice = min(eligible, key=lambda f: (f.cost, f.arrival))
    if choice.cost:
        # The change form doesn't identify which saved card will be debited.
        return f"The lowest on-time fare adds ${choice.cost}. Please confirm the payment method first."
    s.note("Selected the earliest on-time option at no charge.")
    result = visible(s.post(url, {"option": choice.option}))
    conf = re.search(r"Confirmation number:\s*([\w-]+)", result)
    if not conf or choice.name not in result or "You're rebooked" not in result:
        return "BayAir did not return a matching receipt. Please check the trip before retrying."
    report = (f"Rebooked {route[0]} on {choice.name}, departing {choice.departure:%b %d %I:%M %p}, "
              f"arriving {choice.arrival:%b %d %I:%M %p} at no extra cost. Confirmation {conf[1]}.")
    try:
        s.schedule(f"BayAir {choice.name}", choice.departure.isoformat(), choice.arrival.isoformat(), route[0])
        report += " Added the flight to your calendar."
    except Exception:
        report += " I couldn't verify the calendar entry."
    try:
        report += _refund(s, airline, path[1], trip)
    except Exception:
        report += " I couldn't verify the original seat fee refund."
    return report
