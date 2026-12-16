from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    """Put messages saved before sessions existed into one conversation per user."""
    env = api.Environment(cr, SUPERUSER_ID, {})
    orphans = env["lead_ai.message"].search([("session_id", "=", False)])
    for user in orphans.user_id:
        msgs = orphans.filtered(lambda m: m.user_id == user)
        session = env["lead_ai.session"].create({
            "name": msgs[0].content[:60], "user_id": user.id, "last_message_at": msgs[-1].create_date,
        })
        msgs.session_id = session
