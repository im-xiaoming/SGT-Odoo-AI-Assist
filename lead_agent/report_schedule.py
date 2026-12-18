"""Read and change scheduled lead reports (Odoo addon lead_report) for the agent."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import odoo_client
from odoo_client import odoo

UTC = ZoneInfo("UTC")
SELF = {"me", "myself", "i", "tôi", "mình", "em", "anh", "chị", "tao", "tớ"}  # words meaning the person asking
SECTIONS = ["summary", "trend", "sellers", "sources", "teams", "deals", "lost", "pipeline", "ai", "assessment"]
FIELDS = ["name", "period", "repeat", "interval", "interval_unit", "mon", "tue", "wed", "thu", "fri", "sat", "sun",
          "start_at", "end_repeat", "tz", "next_send", "last_sent", "user_ids", "team_id", "active",
          "note", "top_n"] + [f"show_{k}" for k in SECTIONS]
DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


def _local(utc_str, tz):
    if not utc_str:
        return None
    t = datetime.strptime(utc_str, "%Y-%m-%d %H:%M:%S").replace(tzinfo=UTC)
    return t.astimezone(ZoneInfo(tz)).strftime("%Y-%m-%d %H:%M (%A)")  # weekday lets the model/user spot wrong dates


def _show(r):
    users = odoo("res.users", "read", r["user_ids"], fields=["name"]) if r["user_ids"] else []
    out = {"id": r["id"], "name": r["name"], "report_covers": r["period"], "repeat": r["repeat"],
           "start": _local(r["start_at"], r["tz"]), "next_send": _local(r["next_send"], r["tz"]),
           "last_sent": _local(r["last_sent"], r["tz"]), "timezone": r["tz"],
           "end_repeat": r["end_repeat"] or None, "recipients": [u["name"] for u in users],
           "team": r["team_id"] and r["team_id"][1], "active": r["active"],
           "sections": [k for k in SECTIONS if r[f"show_{k}"]], "note": r["note"] or None, "top_n": r["top_n"]}
    if r["repeat"] == "custom":
        out.update(every=r["interval"], unit=r["interval_unit"], weekdays=[d for d in DAYS if r[d]])
    return out


def list_schedules():
    rows = odoo("lead.report", "search_read", [], fields=FIELDS, context={"active_test": False})
    return {"schedules": [_show(r) for r in rows]}


def _ids(model, names, what):
    """Exact-ish name lookup; an error message instead of guessing when a name matches 0 or several records."""
    ids = []
    for n in names:
        found = odoo(model, "search_read", [("name", "ilike", n)], fields=["name"], limit=5)
        exact = [f for f in found if f["name"].lower() == n.lower()]
        found = exact or found
        if len(found) != 1:
            return None, {"error": f"{what} '{n}' matched {len(found) or 'no'} records",
                          "candidates": [f["name"] for f in found],
                          "hint": "Ask the user which person they mean; use \"me\" for the person asking."}
        ids.append(found[0]["id"])
    return ids, None


def _parse_start(start, tz, now=None):
    """'YYYY-MM-DD HH:MM', 'HH:MM' (next upcoming) or 'mon 08:00' (next such day); None if invalid."""
    now = now or datetime.now(ZoneInfo(tz))
    *day, hm = start.strip().lower().split()
    try:
        if day and day[0][:2].isdigit():
            return datetime.strptime(start.strip(), "%Y-%m-%d %H:%M").replace(tzinfo=ZoneInfo(tz))
        t = datetime.strptime(hm, "%H:%M")
    except ValueError:
        return None
    if day and day[0][:3] not in DAYS:
        return None
    at = now.replace(hour=t.hour, minute=t.minute, second=0, microsecond=0)
    ahead = (DAYS.index(day[0][:3]) - now.weekday()) % 7 if day else 0
    at += timedelta(days=ahead)
    return at if at > now else at + timedelta(days=7 if day else 1)


def set_schedule(uid, report_id=None, name=None, report_covers=None, repeat=None, start=None, every=None,
                 unit=None, weekdays=None, end_repeat=None, recipients=None, team=None, active=None,
                 sections=None, note=None, top_n=None):
    """Create a schedule, or update the one given by report_id (or an exact name). Only given fields change."""
    if not report_id and name:
        same = odoo("lead.report", "search", [("name", "=ilike", name)], context={"active_test": False})
        report_id = same[0] if len(same) == 1 else None
    current = odoo("lead.report", "read", [report_id], fields=FIELDS)[0] if report_id else None
    tz = current["tz"] if current else odoo("res.users", "read", [uid], fields=["tz"])[0]["tz"] or "UTC"

    vals = {k: v for k, v in {"name": name, "period": report_covers, "repeat": repeat, "interval": every,
                              "interval_unit": unit, "end_repeat": end_repeat, "active": active,
                              "note": note or (False if note == "" else None), "top_n": top_n}.items()
            if v is not None}
    if start:
        local = _parse_start(start, tz)
        if not local:
            return {"error": "start must be 'YYYY-MM-DD HH:MM', 'HH:MM' or '<mon..sun> HH:MM' (local time)"}
        now = datetime.now(ZoneInfo(tz))
        if not report_id and local < now:
            return {"error": f"start {local:%Y-%m-%d %H:%M (%A)} is in the past; now is {now:%Y-%m-%d %H:%M (%A)}. "
                             "Use 'mon 08:00' or '13:40' instead of a date."}
        vals["start_at"] = local.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S")
    if weekdays is not None:
        bad = [d for d in weekdays if d not in DAYS]
        if bad:
            return {"error": f"unknown weekdays {bad}; use {DAYS}"}
        vals.update({d: d in weekdays for d in DAYS})
        if weekdays:  # chosen days only work as a custom weekly repeat, whatever preset the model also sent
            vals.update(repeat="custom", interval_unit="weeks",
                        interval=every or (2 if repeat == "biweekly" else 1))
    if unit and not weekdays:  # "every N <unit>" is only honoured by the custom repeat
        vals.update(repeat="custom", interval=every or 1)
    if sections is not None:
        bad = [k for k in sections if k not in SECTIONS]
        if bad:
            return {"error": f"unknown sections {bad}; use {SECTIONS}"}
        vals.update({f"show_{k}": k in sections for k in SECTIONS})
    if recipients is not None:
        others = [n for n in recipients if n.strip().lower() not in SELF]
        ids, err = _ids("res.users", others, "Recipient") if others else ([], None)
        if err:
            return err
        vals["user_ids"] = [(6, 0, ids + [uid] * (len(others) < len(recipients)))]
    if team is not None:
        ids, err = _ids("crm.team", [team], "Team") if team else ([False], None)
        if err:
            return err
        vals["team_id"] = ids[0]

    if current:
        odoo("lead.report", "write", [report_id], vals)
    else:
        vals.setdefault("name", "Lead report")
        vals.setdefault("repeat", "never")  # like an alarm: once unless a frequency was given
        vals.setdefault("user_ids", [(6, 0, [uid])])  # default: the person asking
        vals.setdefault("tz", tz)
        report_id = odoo("lead.report", "create", vals)
    return {"saved": _show(odoo("lead.report", "read", [report_id], fields=FIELDS, context={"active_test": False})[0])}


def delete_schedule(report_id, confirm=False):
    """Delete a schedule. Without confirm, only says what would be deleted, so the user can agree first."""
    rows = odoo("lead.report", "search_read", [("id", "=", report_id)], fields=FIELDS, context={"active_test": False})
    if not rows:
        return {"error": f"no report schedule with id {report_id}"}
    if not confirm:
        return {"needs_confirmation": _show(rows[0]),
                "message": "Ask the user to confirm deleting this schedule, then call again with confirm=true."}
    odoo("lead.report", "unlink", [report_id])
    return {"deleted": rows[0]["name"]}
