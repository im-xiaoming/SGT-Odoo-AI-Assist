from datetime import datetime, time, timedelta

import pytz
from dateutil.relativedelta import relativedelta
from markupsafe import Markup, escape

from odoo import api, fields, models
from odoo.addons.base.models.res_partner import _tz_get

GREEN, RED, BLUE, GREY = "#28a745", "#dc3545", "#3b82c4", "#6c757d"
TREND = {"day": "hour", "week": "day", "month": "week", "quarter": "week", "year": "month"}  # bucket size of the trend chart


def _bars(rows, color=BLUE):
    """HTML bar chart (inline styles so it renders in Discuss and email). rows: (label, value, note)."""
    top = max((v for _, v, _ in rows), default=0) or 1
    return Markup("<table style='width:100%;border-collapse:collapse'>") + Markup("").join(
        Markup("<tr><td style='width:28%;padding:2px 6px;white-space:nowrap'>{}</td>"
               "<td><div style='background:{};height:14px;width:{}%;min-width:2px'></div></td>"
               "<td style='width:22%;padding:2px 6px;white-space:nowrap'><b>{}</b> <span style='color:{}'>{}</span>"
               "</td></tr>").format(label, color, round(100 * v / top), f"{v:,.0f}", GREY, note)
        for label, v, note in rows) + Markup("</table>")


def _change(now, before):
    if not before:
        return Markup("")
    pct = 100 * (now - before) / before
    return Markup("<span style='color:{}'>{} {:.1f}%</span>").format(GREEN if pct >= 0 else RED,
                                                                    "▲" if pct >= 0 else "▼", abs(pct))


def _table(head, rows):
    """Plain HTML table; values are escaped by Markup.format."""
    th = Markup("").join(Markup("<th style='padding:3px 8px;background:#f1f3f5;text-align:left'>{}</th>").format(h)
                         for h in head)
    body = Markup("").join(Markup("<tr>") + Markup("").join(
        Markup("<td style='padding:3px 8px;border-top:1px solid #dee2e6'>{}</td>").format(c) for c in r)
        + Markup("</tr>") for r in rows)
    return Markup("<table style='border-collapse:collapse;margin-bottom:8px'><tr>{}</tr>{}</table>").format(th, body)


def _h(title):
    return Markup("<h4 style='margin:16px 0 6px'>{}</h4>").format(title)


class LeadReport(models.Model):
    _name = "lead.report"
    _description = "Scheduled lead report"
    _inherit = ["mail.thread"]

    name = fields.Char(required=True)
    period = fields.Selection([("day", "Yesterday"), ("week", "Last week"), ("month", "Last month"),
                               ("quarter", "Last quarter"), ("year", "Last year")],
                              string="Report Covers", required=True, default="week",
                              help="The last full period before each send, compared with the one before it.")
    user_ids = fields.Many2many("res.users", string="Recipients", required=True)
    team_id = fields.Many2one("crm.team", string="Sales Team", help="Leave empty for all teams.")
    active = fields.Boolean(default=True)
    # Schedule, like an iPhone reminder: first date/time, repeat rule, optional end date.
    start_at = fields.Datetime("Date & Time", required=True, default=lambda self: fields.Datetime.now().replace(
        minute=0, second=0, microsecond=0) + timedelta(hours=1), help="First send. Repeats keep this time of day.")
    repeat = fields.Selection([("never", "Never"), ("daily", "Every Day"), ("weekdays", "Weekdays"),
                               ("weekends", "Weekends"), ("weekly", "Every Week"), ("biweekly", "Every 2 Weeks"),
                               ("monthly", "Every Month"), ("quarterly", "Every 3 Months"),
                               ("halfyearly", "Every 6 Months"), ("yearly", "Every Year"), ("custom", "Custom")],
                              required=True, default="weekly")
    interval = fields.Integer("Every", default=1)
    interval_unit = fields.Selection([("minutes", "Minutes"), ("hours", "Hours"), ("days", "Days"), ("weeks", "Weeks"), ("months", "Months"),
                                      ("years", "Years")], default="weeks")
    mon = fields.Boolean("Mon")
    tue = fields.Boolean("Tue")
    wed = fields.Boolean("Wed")
    thu = fields.Boolean("Thu")
    fri = fields.Boolean("Fri")
    sat = fields.Boolean("Sat")
    sun = fields.Boolean("Sun")
    end_repeat = fields.Date("End Repeat", help="Leave empty to repeat forever.")
    tz = fields.Selection(_tz_get, string="Timezone", required=True,
                          default=lambda self: self.env.user.tz or "UTC")
    next_send = fields.Datetime(compute="_compute_next_send", store=True, readonly=True)
    last_sent = fields.Datetime(readonly=True)
    last_report = fields.Html(readonly=True, sanitize=False)  # built by _body from escaped values only

    # Content
    note = fields.Text("Intro Note", help="Your own text at the top of every report.")
    top_n = fields.Integer("Rows in Top Lists", default=5, help="Biggest deals and AI picks.")
    show_summary = fields.Boolean("Summary", default=True)
    show_trend = fields.Boolean("Trend & Funnel", default=True)
    show_sellers = fields.Boolean("Salespeople", default=True)
    show_sources = fields.Boolean("Sources", default=True)
    show_teams = fields.Boolean("Sales Teams", default=True)
    show_deals = fields.Boolean("Biggest Deals", default=True)
    show_lost = fields.Boolean("Lost Reasons", default=True)
    show_pipeline = fields.Boolean("Pipeline & Forecast", default=True)
    show_ai = fields.Boolean("AI Picks", default=True)
    show_assessment = fields.Boolean("Assessment", default=True)

    _check_top_n = models.Constraint("CHECK(top_n BETWEEN 1 AND 50)", "Rows in top lists must be 1-50.")
    _check_interval = models.Constraint("CHECK(interval >= 1)", "Repeat interval must be at least 1.")

    @api.depends("start_at", "repeat", "interval", "interval_unit", "mon", "tue", "wed", "thu", "fri", "sat",
                 "sun", "end_repeat", "tz")
    def _compute_next_send(self):
        for rep in self:
            rep.next_send = rep._next_after(fields.Datetime.now())

    def _rule(self):
        """Repeat as (unit, every N, weekdays or None)."""
        preset = {"daily": ("days", 1), "weekdays": ("weeks", 1, {0, 1, 2, 3, 4}), "weekends": ("weeks", 1, {5, 6}),
                  "weekly": ("weeks", 1), "biweekly": ("weeks", 2), "monthly": ("months", 1),
                  "quarterly": ("months", 3), "halfyearly": ("months", 6), "yearly": ("years", 1)}
        if self.repeat == "custom":
            days = {i for i, f in enumerate(("mon", "tue", "wed", "thu", "fri", "sat", "sun")) if self[f]}
            unit, n = self.interval_unit or "weeks", max(self.interval, 1)
            return unit, n, (days or None) if unit == "weeks" else None
        unit, n, *days = preset[self.repeat]
        return unit, n, days[0] if days else None

    def _next_after(self, now_utc):
        """First send strictly after now_utc (naive UTC, Odoo's format), or False when the schedule is over."""
        if not self.start_at or not self.repeat:
            return False
        tz = pytz.timezone(self.tz or "UTC")
        start = pytz.utc.localize(self.start_at).astimezone(tz).replace(tzinfo=None)  # local wall time
        now = pytz.utc.localize(now_utc).astimezone(tz).replace(tzinfo=None)
        end = self.end_repeat and datetime.combine(self.end_repeat, time.max)

        def utc(local):
            return tz.localize(local).astimezone(pytz.utc).replace(tzinfo=None)

        if self.repeat == "never":
            return utc(start) if start > now else False
        unit, n, days = self._rule()
        if days is not None:  # chosen weekdays, in every n-th week counted from the start week
            week0 = start.date() - timedelta(days=start.weekday())
            k = max((now.date() - start.date()).days, 0)
            for i in range(k, k + 7 * n + 7):
                t = start + timedelta(days=i)
                if t > now and t.weekday() in days and ((t.date() - week0).days // 7) % n == 0:
                    return utc(t) if not end or t <= end else False
            return False
        # Whole steps from the start (not from the last send), so the 31st stays the 31st or the month's end.
        approx = {"minutes": 60, "hours": 3600, "days": 86400, "weeks": 604800, "months": 2419200,
                  "years": 31536000}[unit] * n  # seconds per step, rounded down so k never overshoots
        k = max(int((now - start).total_seconds() // approx) - 1, 0)
        while True:
            t = start + relativedelta(**{unit: k * n})
            if t > now:
                return utc(t) if not end or t <= end else False
            k += 1

    def _range(self, day):
        """The full period before `day`."""
        if self.period == "day":
            return day - timedelta(days=1), day
        if self.period == "week":
            start = day - timedelta(days=day.weekday() + 7)
            return start, start + timedelta(days=7)
        if self.period == "month":
            end = day.replace(day=1)
            return end - relativedelta(months=1), end
        if self.period == "quarter":
            end = day.replace(month=(day.month - 1) // 3 * 3 + 1, day=1)
            return end - relativedelta(months=3), end
        end = day.replace(month=1, day=1)
        return end - relativedelta(years=1), end

    def _leads(self, dom):
        """Leads of a period with what every section needs; won/lost decided like CRM (won stage, archived)."""
        won_stages = set(self.env["crm.stage"].search([("is_won", "=", True)]).ids)
        rows = self.env["crm.lead"].with_context(active_test=False).search_read(dom, [
            "name", "partner_name", "user_id", "team_id", "source_id", "stage_id", "lost_reason_id", "active",
            "type", "expected_revenue", "create_date", "date_closed"])
        for r in rows:
            r["won"] = r["active"] and r["stage_id"] and r["stage_id"][0] in won_stages
            r["lost"] = not r["active"]
            r["days"] = (r["date_closed"] - r["create_date"]).days if r["won"] and r["date_closed"] else None
        return rows

    @staticmethod
    def _kpis(rows):
        won = [r for r in rows if r["won"]]
        lost = [r for r in rows if r["lost"]]
        days = [r["days"] for r in won if r["days"] is not None]
        k = {"total": len(rows), "won": len(won), "lost": len(lost), "open": len(rows) - len(won) - len(lost),
             "opp": sum(r["type"] == "opportunity" for r in rows),
             "revenue": sum(r["expected_revenue"] for r in won),
             "lost_revenue": sum(r["expected_revenue"] for r in lost),
             "days": sum(days) / len(days) if days else 0}
        k["rate"] = 100 * k["won"] / (k["won"] + k["lost"]) if k["won"] + k["lost"] else 0
        k["deal"] = k["revenue"] / k["won"] if k["won"] else 0
        return k

    def _by(self, rows, field, empty):
        """Per-group KPIs, most won revenue first."""
        groups = {}
        for r in rows:
            groups.setdefault(r[field][1] if r[field] else empty, []).append(r)
        return sorted(((name, self._kpis(g)) for name, g in groups.items()),
                      key=lambda x: (-x[1]["revenue"], -x[1]["total"]))

    def _body(self, start, end):
        Lead = self.env["crm.lead"].with_context(active_test=False)
        team = [("team_id", "=", self.team_id.id)] if self.team_id else []
        dom = team + [("create_date", ">=", start), ("create_date", "<", end)]
        prev_start = start - (end - start) if self.period in ("day", "week") else start - relativedelta(
            months={"month": 1, "quarter": 3, "year": 12}[self.period])
        rows = self._leads(dom)
        now, prev = self._kpis(rows), self._kpis(self._leads(team + [("create_date", ">=", prev_start),
                                                                      ("create_date", "<", start)]))
        cur = self.env.company.currency_id.name
        money = lambda v: f"{v:,.0f} {cur}"
        title = f"{start:%Y-%m-%d} to {end - timedelta(days=1):%Y-%m-%d}"
        out = [Markup("<p>Leads created <b>{}</b>{}. Changes are vs the previous {}.</p>").format(
            title, f" - team {self.team_id.name}" if self.team_id else "", self.period)]
        if self.note:
            out.append(Markup("<p style='white-space:pre-wrap;border-left:3px solid {};padding-left:8px'>{}</p>")
                       .format(BLUE, self.note))
        marks = []  # (section, start index in out): sections are always computed, shown only if enabled

        def mark(key):
            marks.append((key, len(out)))

        def pts(a, b):
            return Markup("<span style='color:{}'>{:+.1f} pts</span>").format(GREEN if a >= b else RED, a - b)

        # 1. Summary
        mark("summary")
        out += [_h("Summary"), _table(["", "This period", "Previous", "Change"], [
            ("New leads", f"{now['total']:,}", f"{prev['total']:,}", _change(now["total"], prev["total"])),
            ("Converted to opportunity", f"{now['opp']:,}", f"{prev['opp']:,}", _change(now["opp"], prev["opp"])),
            ("Won", f"{now['won']:,}", f"{prev['won']:,}", _change(now["won"], prev["won"])),
            ("Lost", f"{now['lost']:,}", f"{prev['lost']:,}", _change(now["lost"], prev["lost"])),
            ("Still open", f"{now['open']:,}", f"{prev['open']:,}", _change(now["open"], prev["open"])),
            ("Win rate (won / closed)", f"{now['rate']:.1f}%", f"{prev['rate']:.1f}%", pts(now["rate"], prev["rate"])),
            ("Won revenue", money(now["revenue"]), money(prev["revenue"]), _change(now["revenue"], prev["revenue"])),
            ("Average deal size", money(now["deal"]), money(prev["deal"]), _change(now["deal"], prev["deal"])),
            ("Lost revenue", money(now["lost_revenue"]), money(prev["lost_revenue"]),
             _change(now["lost_revenue"], prev["lost_revenue"])),
            ("Avg days to win", f"{now['days']:.0f}", f"{prev['days']:.0f}", ""),
        ])]

        # 2. Trend and funnel
        g = TREND[self.period]
        fmt = {"hour": "%H:00", "day": "%a %d/%m", "week": "Week of %d/%m", "month": "%b %Y"}[g]
        won_by = dict(Lead._read_group(dom + [("active", "=", True), ("stage_id.is_won", "=", True)],
                                       [f"create_date:{g}"], ["__count"]))
        trend = Lead._read_group(dom, [f"create_date:{g}"], ["__count"], order=f"create_date:{g}")
        mark("trend")
        out += [_h("New leads over time"),
                _bars([(d.strftime(fmt), n, f"{won_by.get(d, 0)} won") for d, n in trend]),
                _h("Funnel"),
                _bars([("New leads", now["total"], ""),
                       ("Opportunities", now["opp"], f"{100 * now['opp'] / (now['total'] or 1):.0f}%"),
                       ("Won", now["won"], f"{100 * now['won'] / (now['total'] or 1):.0f}%")], GREEN)]

        # 3. Breakdown tables
        def breakdown(field, empty, label):
            return _table([label, "Leads", "Won", "Lost", "Open", "Win %", "Won revenue", "Avg deal", "Days to win"],
                          [(n, k["total"], k["won"], k["lost"], k["open"], f"{k['rate']:.0f}%", money(k["revenue"]),
                            money(k["deal"]), f"{k['days']:.0f}" if k["won"] else "-")
                           for n, k in self._by(rows, field, empty)])

        sellers = self._by(rows, "user_id", "Unassigned")
        sources = self._by(rows, "source_id", "None")
        mark("sellers")
        out += [_h("Salespeople"), breakdown("user_id", "Unassigned", "Salesperson")]
        mark("sources")
        out += [_h("Sources"), breakdown("source_id", "None", "Source")]
        mark("teams")
        if not self.team_id and len({r["team_id"] and r["team_id"][0] for r in rows}) > 1:
            out += [_h("Sales teams"), breakdown("team_id", "No team", "Team")]

        # 4. Deals
        won_rows = sorted((r for r in rows if r["won"]), key=lambda r: -r["expected_revenue"])[:self.top_n or 5]
        lost_rows = sorted((r for r in rows if r["lost"]), key=lambda r: -r["expected_revenue"])[:self.top_n or 5]
        mark("deals")
        if won_rows:
            out += [_h("Biggest won deals"), _table(["Lead", "Customer", "Salesperson", "Revenue", "Days to win"], [
                (r["name"], r["partner_name"] or "-", r["user_id"] and r["user_id"][1] or "-",
                 money(r["expected_revenue"]), r["days"] if r["days"] is not None else "-") for r in won_rows])]
        if lost_rows:
            out += [_h("Biggest lost deals"), _table(["Lead", "Customer", "Salesperson", "Revenue", "Reason"], [
                (r["name"], r["partner_name"] or "-", r["user_id"] and r["user_id"][1] or "-",
                 money(r["expected_revenue"]), r["lost_reason_id"] and r["lost_reason_id"][1] or "-")
                for r in lost_rows])]

        # 5. Lost reasons
        reasons = Lead._read_group(dom + [("active", "=", False)], ["lost_reason_id"],
                                   ["__count", "expected_revenue:sum"], order="__count desc", limit=6)
        mark("lost")
        out += [_h("Why leads were lost"),
                _bars([(r.name or "No reason", n, f"{100 * n / (now['lost'] or 1):.0f}% · {money(v or 0)}")
                       for r, n, v in reasons], RED)]

        # 6. Open pipeline today (not limited to the period), with forecast
        open_dom = team + [("active", "=", True), ("stage_id.is_won", "=", False)]
        stages = Lead._read_group(open_dom, ["stage_id"], ["__count", "expected_revenue:sum"], order="stage_id")
        open_leads = Lead.search(open_dom)
        forecast = sum(l.expected_revenue * l.probability / 100 for l in open_leads)
        mark("pipeline")
        out += [_h("Open pipeline now (by stage)"),
                _bars([(s.name, n, money(r or 0)) for s, n, r in stages], GREY),
                Markup("<p>Weighted forecast (revenue × CRM probability): <b>{}</b>").format(money(forecast))]
        has_ai = "ml_win_probability" in Lead._fields
        if has_ai:
            ai = sum(l.expected_revenue * l.ml_win_probability for l in open_leads)
            out[-1] += Markup("<br/>AI forecast (revenue × AI win probability, next 30 days): <b>{}</b>").format(
                money(ai))
        out[-1] += Markup("</p>")

        # 7. AI picks, when lead_ml is installed
        mark("ai")
        if has_ai:
            picks = Lead.search(open_dom + [("ml_scored_at", "!=", False)], order="ml_win_probability desc",
                                limit=self.top_n or 5)
            if picks:
                out += [_h("Leads to prioritize (AI win probability)"),
                        _table(["Lead", "Stage", "Salesperson", "Expected revenue", "Win chance"], [
                            (l.name, l.stage_id.name, l.user_id.name or "-", money(l.expected_revenue),
                             f"{100 * l.ml_win_probability:.0f}%") for l in picks])]

        # 8. Assessment: plain rules, no AI
        notes = []
        if prev["total"]:
            d = 100 * (now["total"] - prev["total"]) / prev["total"]
            if abs(d) >= 10:
                notes.append(f"Lead volume {'grew' if d > 0 else 'dropped'} {abs(d):.0f}% vs the previous {self.period}.")
        if now["won"] + now["lost"] and prev["won"] + prev["lost"]:
            d = now["rate"] - prev["rate"]
            notes.append(f"Win rate {'improved' if d >= 0 else 'fell'} {abs(d):.1f} pts to {now['rate']:.1f}%.")
        if now["open"] > now["won"] + now["lost"]:
            notes.append(f"{now['open']:,} of {now['total']:,} leads are still open, so won and win rate "
                         f"for this period will still go up.")
        if now["days"] and prev["days"]:
            notes.append(f"Deals took {now['days']:.0f} days to win on average "
                         f"({'faster' if now['days'] <= prev['days'] else 'slower'} than {prev['days']:.0f}).")
        closed = [(n, k) for n, k in sources if k["won"] + k["lost"] >= 5]
        if len(closed) >= 2:
            best, worst = max(closed, key=lambda x: x[1]["rate"]), min(closed, key=lambda x: x[1]["rate"])
            notes.append(f"Best source: {best[0]} ({best[1]['rate']:.0f}% win); "
                         f"weakest: {worst[0]} ({worst[1]['rate']:.0f}% win).")
        if sellers and sellers[0][1]["revenue"]:
            notes.append(f"Top seller: {sellers[0][0]} with {money(sellers[0][1]['revenue'])} won.")
        weak = [(n, k) for n, k in sellers if k["won"] + k["lost"] >= 10 and k["rate"] < now["rate"] / 2]
        if weak:
            notes.append("Needs support (win rate under half the average): "
                         + ", ".join(f"{n} ({k['rate']:.0f}%)" for n, k in weak) + ".")
        if reasons and now["lost"]:
            notes.append(f"Main lost reason: {reasons[0][0].name or 'No reason'} "
                         f"({100 * reasons[0][1] / now['lost']:.0f}% of lost leads).")
        if not now["total"]:
            notes.append("No new leads in this period.")
        mark("assessment")
        out += [_h("Assessment"),
                Markup("<ul>") + Markup("").join(Markup("<li>{}</li>").format(n) for n in notes) + Markup("</ul>")]
        bounds = marks + [(None, len(out))]
        shown = [x for (key, a), (_, b) in zip(bounds, bounds[1:]) if self[f"show_{key}"] for x in out[a:b]]
        return title, Markup("").join(out[:marks[0][1]] + shown)

    def _report_day(self):
        """Report date: context `report_date` (YYYY-MM-DD, for testing old data), else today in the report tz."""
        if self.env.context.get("report_date"):
            return fields.Date.to_date(self.env.context["report_date"])
        return pytz.utc.localize(fields.Datetime.now()).astimezone(pytz.timezone(self.tz or "UTC")).date()

    def _build(self):
        title, body = self._body(*self._range(self._report_day()))
        self.last_report = body
        return title, body

    def _send(self):
        for rep in self:
            title, body = rep._build()
            rep.message_notify(partner_ids=rep.user_ids.partner_id.ids, body=body, subject=f"{rep.name}: {title}")
            rep.write({"last_sent": fields.Datetime.now(), "next_send": rep._next_after(fields.Datetime.now())})

    def action_preview(self):
        for rep in self:
            rep._build()
        return True

    def action_send_now(self):
        self._send()
        return True

    @api.model
    def _cron_send(self):
        self.search([("next_send", "<=", fields.Datetime.now())])._send()
