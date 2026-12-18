import requests

from odoo import fields, models
from odoo.exceptions import UserError


class CrmLead(models.Model):
    _inherit = "crm.lead"

    ai_suggested_user_id = fields.Many2one("res.users", "Suggested Salesperson", readonly=True, copy=False)
    ai_suggestion = fields.Text("Why", readonly=True, copy=False)

    def _assign_api(self, method, path, timeout=30, json=None):
        url = self.env["ir.config_parameter"].sudo().get_str("lead_assign.api_url", "http://127.0.0.1:8300")
        try:
            r = requests.request(method, f"{url}{path}", timeout=timeout, json=json)
        except requests.RequestException:
            raise UserError(f"Cannot reach the lead assignment API ({url}). Check that it is running on port 8300.")
        if r.status_code != 200:
            raise UserError(f"Lead assignment API error: {r.text}")
        return r.json()

    def _assign_features(self):
        """Lead features the model was trained on (known before anyone takes the lead)."""
        self.ensure_one()
        lead = self.with_context(lang="en_US")  # the model knows English names
        company = lead.partner_id.commercial_partner_id
        if not company and lead.partner_name:
            company = company.search([("name", "=", lead.partner_name), ("parent_id", "=", False)], limit=1)
        return {"country": lead.country_id.name or "", "industry": company.industry_id.name or "",
                "source": lead.source_id.name or "", "campaign": lead.campaign_id.name or "",
                "function": lead.function or "", "employees": company.x_employee_count,
                "tags": lead.tag_ids.mapped("name")}

    def action_suggest_user(self):
        """Suggest a salesperson from the lead's team for each selected lead. Nobody is assigned yet.

        Raises:
            UserError: A lead is closed or has no team members, or the API is down.
        """
        for lead in self:
            if lead.won_status != "pending" or not lead.team_id.member_ids:
                raise UserError(f"'{lead.name}' must be open and in a sales team with members.")
        # sudo: workload must count every open lead, not only those the current user may read.
        # The selected leads are being reassigned, so they do not count as existing workload.
        load = self.sudo()._read_group(
            [("user_id", "in", self.team_id.member_ids.ids), ("won_status", "=", "pending"), ("id", "not in", self.ids)],
            ["user_id"], ["__count"])
        picks = self._assign_api("POST", "/match", timeout=60, json={
            "leads": [{"features": lead._assign_features(), "users": lead.team_id.member_ids.mapped("name")}
                      for lead in self],
            "open_leads": {u.name: n for u, n in load}})
        for lead, res in zip(self, picks):
            lines = [f"{x['user']}: {x['win_probability']:.0%} chance to win, industry fit {x['industry_fit']:+.2f}, "
                     f"{x['open_leads']} open leads{'' if x['has_room'] else ' (full)'}" for x in res["ranking"][:3]]
            user = lead.team_id.member_ids.filtered(lambda u: u.name == res["user"])[:1]
            lead.write({"ai_suggested_user_id": user.id, "ai_suggestion": "\n".join(lines)})
        return True

    def action_assign_suggested(self):
        """Give the selected leads to their suggested salesperson."""
        for lead in self.filtered("ai_suggested_user_id"):
            lead.user_id = lead.ai_suggested_user_id
        return True

    def _assign_notify(self, message, kind="info"):
        return {"type": "ir.actions.client", "tag": "display_notification",
                "params": {"title": "AI Lead Assignment", "message": message, "type": kind, "sticky": kind != "info"}}

    def action_assign_train(self):
        """Menu button: retrain in the background on the API side."""
        self._assign_api("POST", "/train")
        return self._assign_notify("Retraining started (under a minute). Check progress in 'Training Status'.")

    def action_assign_train_status(self):
        """Menu button: live model version and state of the last retrain."""
        t, live = self._assign_api("GET", "/train"), self._assign_api("GET", "/health")["model"]
        if t["status"] == "failed":
            return self._assign_notify("Training failed:\n" + t.get("log", "")[-500:], "danger")
        if t["status"] == "done":
            return self._assign_notify(f"Finished at {t['finished'][:19]}. Using {live}"
                                       + (" (new version not promoted)." if t["version_now"] == t["version_before"]
                                          else "."), "success")
        return self._assign_notify(f"Training: {t['status']}. Using {live}.")
