from odoo import api, fields, models


class LeadAISettings(models.Model):
    """Per-user model choice for the AI assistant, edited from the chat screen."""
    _name = "lead_ai.settings"
    _description = "AI Assistant model settings"

    user_id = fields.Many2one("res.users", required=True, ondelete="cascade", default=lambda self: self.env.user)
    provider = fields.Selection([("ollama", "Ollama (local)"), ("openai", "OpenAI-compatible API")],
                                default="ollama", required=True)
    model = fields.Char(help="Empty = the agent's default model")
    base_url = fields.Char(help="Empty = default (local Ollama / api.openai.com)")
    # shortcut: stored in plain text like other Odoo provider keys; only the owner (and admins) can read it.
    api_key = fields.Char()
    max_output_tokens = fields.Integer(help="0 = agent default, -1 = no limit")
    context_window = fields.Integer(help="Ollama only; 0 = agent default")
    max_messages = fields.Integer(help="Recent messages the model sees; 0 = agent default")

    _user_uniq = models.Constraint("UNIQUE (user_id)", "One AI settings record per user.")

    @api.model
    def mine(self):
        return self.search([("user_id", "=", self.env.uid)]) or self.create({})
