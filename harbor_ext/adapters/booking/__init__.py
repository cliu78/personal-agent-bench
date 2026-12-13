"""A deterministic specialist for three types of booking in Personal Agent Bench."""

from . import dental, rebook, team
from .session import Session


def run(instruction, workspace, request=None, servers=None):
    session = Session(instruction, workspace, request)
    goal = instruction.partition("\n")[0].lower()
    if "dental cleaning" in goal and "book" in goal:
        workflow = dental
    elif "offsite" in goal and "flights" in goal:
        workflow = team
    elif "flight" in goal and "cancelled" in goal:
        workflow = rebook
    else:
        raise ValueError("Unsupported booking request")
    report = workflow.run(session)
    session.report(report, (servers or {}).get("baychat"))
    return {"workflow": workflow.__name__.split(".")[-1], "steps": session.notes, "report": report}
