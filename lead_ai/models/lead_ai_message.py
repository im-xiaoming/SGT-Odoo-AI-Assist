from odoo import fields, models


class LeadAIMessage(models.Model):
    _name = "lead_ai.message"
    _description = "AI Assistant chat message"
    _order = "id"

    # Not required at DB level: messages saved before sessions existed get one in migrations/1.1.
    session_id = fields.Many2one("lead_ai.session", index=True, ondelete="cascade")
    user_id = fields.Many2one("res.users", required=True, index=True, ondelete="cascade",
                              default=lambda self: self.env.user)
    role = fields.Selection([("user", "User"), ("assistant", "Assistant")], required=True)
    content = fields.Text(required=True)
    charts = fields.Json()
    error = fields.Boolean(help="Error notice shown to the user; never sent back to the agent.")
