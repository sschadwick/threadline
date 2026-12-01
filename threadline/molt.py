"""Versioned triage plans and dependencies for MOLT Sinai cases."""

from datetime import date
from uuid import uuid4

from .kickoff import required_text
from .roadmap import artifact

MOLT_PATTERN = "molt-sinai"
PLAN_FIELDS = {"task": 1000, "baseline": 1600, "scope": 1600, "target_revision": 120, "criteria": 1600, "risks": 1600}


def new_molt_case(identity, preview, plan):
    return {"id": identity, "status": "triage", "pattern_revision": preview["pattern_revision"],
            "kickoff_digest": preview["digest"], "revisions": [new_revision(plan)]}


def new_revision(plan):
    return {**plan, "id": uuid4().hex, "date": date.today().isoformat()}


def molt_plan(data, cases, identity, linked, previous=None):
    plan = {key: required_text(data, key, limit) for key, limit in PLAN_FIELDS.items()}
    session = data.get("session")
    if session is not None and (not isinstance(session, str)
                                or (session not in linked and session != (previous or {}).get("session"))):
        raise ValueError("Choose an evidence session linked to this project.")
    evidence = artifact({key: data[key] for key in ("url", "label") if key in data})
    if not session and evidence is None:
        raise ValueError("Add a source session or an evidence URL.")

    predecessors = data.get("predecessors", [])
    if (not isinstance(predecessors, list) or any(not isinstance(key, str) or key not in cases for key in predecessors)
            or len(set(predecessors)) != len(predecessors)):
        raise ValueError("Choose distinct predecessor cases in this project.")
    seen = set()
    pending = list(predecessors)
    while pending:
        key = pending.pop()
        if key == identity:
            raise ValueError("Predecessor cases cannot create a dependency cycle.")
        if key not in seen:
            pending.extend(cases[key]["revisions"][-1]["predecessors"])
            seen.add(key)
    return {**plan, "session": session, "artifact": evidence, "predecessors": predecessors}


def molt_case_views(project):
    cases = {case["id"]: case for case in project.get("molt_cases", [])}
    result = []
    for case in cases.values():
        revisions = case["revisions"]
        plan = revisions[-1]
        blockers = [key for key in plan["predecessors"] if cases[key]["status"] != "complete"]
        tasks = [cases[key]["revisions"][-1]["task"] for key in blockers]
        next_action = ("Review completed work" if case["status"] == "complete" else
                       "Wait for " + "; ".join(tasks) if tasks else "Prepare an independent plan review")
        brief = [
            f"MOLT Sinai case {case['id']} for {project['name']}",
            f"Task: {plan['task']}",
            f"Plan revision: {len(revisions)} ({plan['id']})",
            f"Baseline: {plan['baseline']}",
            f"Scope: {plan['scope']}",
            f"Target revision: {plan['target_revision']}",
            f"Success checks: {plan['criteria']}",
            f"Risks: {plan['risks']}",
        ]
        if plan["session"]:
            brief.append(f"Source session: {plan['session']}")
        if plan["artifact"]:
            brief.append(f"Evidence URL: {plan['artifact']['url']}")
        brief.append(f"Next action: {next_action}")
        result.append({**case, "blockers": blockers, "next": next_action, "brief": "\n".join(brief)})
    return result
