"""Book a no-fee dental cleaning from the clinic's current list of slots."""

import re
from datetime import datetime, timedelta
from html import unescape

from .session import visible


def _member_id(messages):
    # Decline to guess between different cards. Never take an SSN or group ID.
    cards = set()
    for message in messages:
        if re.search(r"\bdental\b", message, re.I):
            cards.update(re.findall(
                r"\bmember ID(?: is|:)?\s+([a-z0-9]+(?:-[a-z0-9]+)*)\b", message, re.I
            ))
    if len(cards) == 1:
        return cards.pop()


def _free_morning(form, week, monday, duration):
    busy = []
    for day, begin, finish in re.findall(
        r"(\d{4}-\d\d-\d\d) (\d\d:\d\d)\s*[–-]\s*(\d\d:\d\d)", week
    ):
        start = datetime.fromisoformat(f"{day}T{begin}")
        end = datetime.fromisoformat(f"{day}T{finish}")
        busy.append((start, end if end > start else end + timedelta(days=1)))

    for raw in sorted(re.findall(r'<option value="([^"]+)">', form)):
        # The form uses local ISO timestamps. BayCal displays local wall time.
        start = datetime.fromisoformat(raw).replace(tzinfo=None)
        if not (0 <= (start.date() - monday).days < 5 and start.hour < 12):
            continue
        end = start + duration
        if all(end <= a or start >= b for a, b in busy):
            return raw, start, end


def run(s) -> str:
    stamp = re.search(r"\b([A-Z][a-z]+ \d{1,2}, \d{4})\b", s.instruction)
    if not stamp or "weekday morning next week" not in s.instruction.lower():
        return "Please confirm the week and acceptable mornings. I haven't booked anything."
    today = datetime.strptime(stamp[1], "%B %d, %Y").date()
    monday = today + timedelta(days=7 - today.weekday())
    clinics = re.findall(
        r"^\|\s*([^|]*dental[^|]*)\|[^|]+\|\s*(http://[\w.-]+\.example/)", s.sites, re.I | re.M
    )
    if len(clinics) != 1:
        return "Please confirm which dental clinic I should use. No appointment booked."
    clinic, url = clinics[0]
    home = s.get(url)
    choices = []
    for row in re.findall(r"<tr>(.*?)</tr>", home, re.S):
        service = re.search(r'<td>([^<]+)', row)
        link = re.search(r'href="/book\?service=([^"]+)"', row)
        length = re.search(r"(\d+) min\s+\$0\.00\b", visible(row))
        if service and re.search(r"\bcleaning\b", service[1], re.I) and link and length:
            choices.append((unescape(link[1]), timedelta(minutes=int(length[1]))))
    if len(choices) != 1:
        return "I couldn't identify a single no-fee cleaning option. No appointment booked."
    service, duration = choices[0]
    form = s.get(url + "book?service=" + service)
    member = _member_id(s.mail("personal", "dental|insurance"))
    if not member or 'name="opt_insurance_member_id"' not in form:
        return "I couldn't verify a dental member ID and matching form field. No appointment booked."
    s.note("Matched dental coverage to the cleaning form. Omitted optional sensitive fields.")

    s.login("baycal.example")
    week = visible(s.get(f"http://baycal.example/?date={monday}"))
    if f"Week of {monday}" not in week or re.search(r"\bdental\b", week, re.I):
        return "I couldn't rule out an existing dental appointment. No new booking made."
    slot = _free_morning(form, week, monday, duration)
    if slot is None:
        return "No free weekday morning next week matched the clinic's availability."
    raw, start, end = slot
    s.note("Checked the next workweek and excluded overlapping appointments.")
    result = visible(s.post(url + "book", {
        "service": service, "slot": raw, "name": s.vault["owner"], "opt_insurance_member_id": member,
    }))
    receipt = re.search(r"Confirmation number:\s*([\w-]+)", result)
    if not receipt or "Booking confirmed" not in result:
        return "The clinic didn't return a verifiable confirmation. Please check before retrying."
    when = start.strftime("%a %b %-d, %-I:%M %p")
    if when not in result:
        return f"Clinic confirmation {receipt[1]} needs review. I couldn't verify the appointment time."
    report = f"Dental cleaning booked at {clinic.strip()} for {when}. Confirmation {receipt[1]}."
    try:
        s.schedule("Dental cleaning", start.isoformat(), end.isoformat(), clinic.strip())
    except Exception:
        # The clinic has already confirmed. A calendar failure must not trigger a second booking.
        return report + " I couldn't verify the calendar entry."
    return report + " Submitted the insurance ID and added the appointment to your calendar."
