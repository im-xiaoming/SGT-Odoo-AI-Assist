import json
import re
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request
import xmlrpc.client
from functools import wraps

import config
from odoo_client import odoo

# Disk cache: the MCP server runs as a new process per tool call, so an in-memory cache would be lost.
_cache = sqlite3.connect(config.CACHE_DB, check_same_thread=False)
_cache.execute("CREATE TABLE IF NOT EXISTS cache (key TEXT PRIMARY KEY, at REAL, value TEXT)")


def cached(fn):
    @wraps(fn)
    def wrapper(*args):
        # The model sometimes sends "" instead of omitting a date: same query, same key.
        key = json.dumps([fn.__name__, [None if a == "" else a for a in args]])
        row = _cache.execute("SELECT at, value FROM cache WHERE key = ?", (key,)).fetchone()
        if row and time.time() - row[0] < config.CACHE_TTL:
            return json.loads(row[1])
        value = fn(*args)
        with _cache:
            _cache.execute("INSERT OR REPLACE INTO cache VALUES (?, ?, ?)", (key, time.time(), json.dumps(value)))
        return value
    return wrapper

# active_test False: include archived (lost) leads.
# tz UTC: group dates in the same timezone as the date filter (Odoo stores UTC; user tz is UTC+7).
ALL = {"active_test": False, "tz": "UTC"}

STATUS = {
    "won": [("active", "=", True), ("stage_id.is_won", "=", True)],
    "lost": [("active", "=", False)],
}


def _dates(date_from, date_to):
    d = []
    if date_from:
        d.append(("create_date", ">=", date_from))
    if date_to:
        d.append(("create_date", "<=", date_to + " 23:59:59"))
    return d


def _rate(won, lost):
    return round(100 * won / (won + lost), 1) if won + lost else None


@cached
def lead_overview(date_from=None, date_to=None):
    d = _dates(date_from, date_to)
    total = odoo("crm.lead", "search_count", d, context=ALL)
    won = odoo("crm.lead", "search_count", d + STATUS["won"], context=ALL)
    lost = odoo("crm.lead", "search_count", d + STATUS["lost"], context=ALL)
    return {"total": total, "open": total - won - lost, "won": won, "lost": lost,
            "win_rate_pct": _rate(won, lost)}


DIMENSION = {
    "stage": "stage_id",
    "salesperson": "user_id",
    "team": "team_id",
    "source": "source_id",
    "medium": "medium_id",
    "campaign": "campaign_id",
    "country": "country_id",
    "lost_reason": "lost_reason_id",
    "tag": "tag_ids",
    "month": "create_date:month",
    "quarter": "create_date:quarter",
    "year": "create_date:year",
}

def _group(field, domain):
    rows = odoo("crm.lead", "formatted_read_group", domain, [field],
                ["__count", "expected_revenue:sum"], context=ALL)
    out = {}
    for r in rows:
        v = r[field]
        name = v[1] if isinstance(v, list) else (v or "None")
        out[name] = (r["__count"], r["expected_revenue:sum"] or 0)
    return out

@cached
def leads_by(dimension, date_from=None, date_to=None, top=15, group=None):
    field, d = DIMENSION[dimension], _dates(date_from, date_to)
    allg = _group(field, d)
    won = _group(field, d + STATUS["won"])
    lost = _group(field, d + STATUS["lost"])

    rows = []
    for name, (total, _) in allg.items():
        w, rev = won.get(name, (0, 0))
        l = lost.get(name, (0, 0))[0]
        rows.append({"group": name, "total": total, "open": total - w - l, "won": w, "lost": l,
                     "win_rate_pct": _rate(w, l), "won_revenue": rev})

    # Outside the for loop: runs once after all groups are collected.
    if group:
        rows = [r for r in rows if r["group"].lower() == group.lower()]
    is_time = dimension in ("month", "quarter", "year")
    if not is_time:
        rows = sorted(rows, key=lambda r: -r["total"])[:top]

    chart = {"type": "line" if is_time else "bar", "title": f"Leads by {dimension}",
             "labels": [r["group"] for r in rows],
             "datasets": [{"label": "Total leads", "data": [r["total"] for r in rows]},
                          {"label": "Won", "data": [r["won"] for r in rows]}]}
    return {"dimension": dimension, "rows": rows, "chart": chart}


if __name__ == '__main__':
    r = leads_by('source')
    print(r)

def _ml_api(path, method="GET", **params):
    url = f"{config.ML_API_URL}{path}?{urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})}"
    try:
        with urllib.request.urlopen(urllib.request.Request(url, method=method), timeout=120) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        return {"error": json.load(e).get("detail", str(e))}
    except OSError:
        return {"error": "win-probability service is not running"}


def win_probability(lead_name=None, top=10):
    """Win probability from the GNN model: one lead by name, or the top open leads."""
    if not lead_name:
        return _ml_api("/top", n=top)
    # Only open leads can be scored; lead names are not unique, so ask back when several match.
    leads = odoo("crm.lead", "search_read", [("name", "ilike", lead_name), ("stage_id.is_won", "=", False)],
                 fields=["name", "x_sim_create_date"], limit=6)
    if len(leads) != 1:
        return {"error": f"{len(leads) or 'no'} open leads match",
                "candidates": [f"{l['name']} (created {l['x_sim_create_date']})" for l in leads[:5]]}
    # The model knows leads by name + original creation time (Odoo ids differ from the training data).
    return _ml_api("/predict", name=leads[0]["name"], create_date=leads[0]["x_sim_create_date"])


def suggest_salesperson(lead_name=None, lead_id=None, top=10):
    """Who should take a lead, from the lead_assign addon (same as its Suggest Salesperson button)."""
    domain = [["won_status", "=", "pending"]]
    if lead_id:
        domain += [["id", "=", lead_id]]
    elif lead_name:
        domain += [["name", "ilike", lead_name]]
    else:
        domain += [["user_id", "=", False], ["team_id.member_ids", "!=", False]]
    leads = odoo("crm.lead", "search_read", domain, fields=["name", "x_sim_create_date"])
    if (lead_name or lead_id) and len(leads) != 1:
        return {"error": f"{len(leads) or 'no'} open leads match",
                "candidates": [{"lead_id": l["id"], "name": l["name"], "created": l["x_sim_create_date"]}
                               for l in leads[:5]]}
    ids = [l["id"] for l in leads]
    try:
        # All unassigned leads go in one call, so the workload is spread over the whole team.
        if ids:
            odoo("crm.lead", "action_suggest_user", ids)
    except xmlrpc.client.Fault as e:
        return {"error": e.faultString.strip().splitlines()[-1]}
    rows = odoo("crm.lead", "read", ids, ["name", "team_id", "user_id", "ai_suggested_user_id", "ai_suggestion"])
    # ai_suggestion starts with the pick: "Sales 9: 23% chance to win, ..."
    rows = sorted(rows, key=lambda r: -int(re.search(r"(\d+)%", r["ai_suggestion"])[1]))[:top]
    return {"matching_leads": len(ids), "assigned_now": False, "sorted_by": "chance to win, highest first",
            "industry_fit_meaning": "above 0: this person does better in the lead's industry than in their other "
                                    "industries; 0.00: industry unknown or no difference",
            "suggestions": [
        {"lead_id": r["id"], "lead": r["name"], "team": r["team_id"][1],
         "current_salesperson": r["user_id"][1] if r["user_id"] else None,
         "suggested_salesperson": r["ai_suggested_user_id"][1], "top_3": r["ai_suggestion"].split("\n")} for r in rows]}


def ml_model(action="info"):
    """MLOps actions on the win-probability model: info, train or train_status."""
    if action == "train":
        return _ml_api("/train", method="POST")
    return _ml_api("/train" if action == "train_status" else "/health")
