from odoo import fields, models


class LeadAISession(models.Model):
    _name = "lead_ai.session"
    _description = "AI Assistant conversation"
    _order = "last_message_at desc, id desc"

    name = fields.Char(required=True)
    user_id = fields.Many2one("res.users", required=True, index=True, ondelete="cascade",
                              default=lambda self: self.env.user)
    last_message_at = fields.Datetime(default=fields.Datetime.now)
    message_ids = fields.One2many("lead_ai.message", "session_id")
    # Context manager: messages up to this id are no longer sent to the agent (cleared or summarized).
    context_start_id = fields.Integer()
    context_summary = fields.Text()
