import requests

from odoo import fields, http
from odoo.exceptions import AccessError, MissingError
from odoo.http import request

AGENT_URL = "http://127.0.0.1:8100"
HISTORY_LIMIT = 20  # messages sent only to rebuild a thread the agent lost on restart
FIELDS = ["role", "content", "charts", "error"]


class LeadAIController(http.Controller):

    def _sessions(self):
        # The agent reads all CRM data with the admin API key, so limit it to sales managers.
        if not request.env.user.has_group("sales_team.group_sale_manager"):
            raise AccessError("Only Sales managers can use the AI assistant.")
        return request.env["lead_ai.session"].search([("user_id", "=", request.env.uid)])

    def _session(self, session_id):
        session = self._sessions().filtered(lambda s: s.id == session_id)
        if not session:
            raise MissingError("This conversation no longer exists.")
        return session

    @http.route("/lead_ai/sessions", type="jsonrpc", auth="user")
    def sessions(self):
        return self._sessions().read(["name"])

    @http.route("/lead_ai/history", type="jsonrpc", auth="user")
    def history(self, session_id):
        return self._session(session_id).message_ids.read(FIELDS)

    @http.route("/lead_ai/delete", type="jsonrpc", auth="user")
    def delete(self, session_id):
        self._session(session_id).unlink()
        try:  # also drop the agent's saved thread; if the agent is down, it just stays in its DB
            requests.delete(f"{AGENT_URL}/threads/odoo-{session_id}", timeout=10)
        except requests.RequestException:
            pass
        return True

    @http.route("/lead_ai/chat", type="jsonrpc", auth="user")
    def chat(self, question, session_id=None):
        if session_id:
            session = self._session(session_id)
        else:
            self._sessions()  # access check
            session = request.env["lead_ai.session"].create({"name": question[:60]})
        past = session.message_ids.filtered(lambda m: not m.error)[-HISTORY_LIMIT:]
        Message = request.env["lead_ai.message"]
        Message.create({"session_id": session.id, "role": "user", "content": question})
        payload = {
            "thread_id": f"odoo-{session.id}",  # keep in sync with delete()
            "user_id": str(request.env.uid),
            "question": question,
            "history": [{"role": m.role, "content": m.content} for m in past],
        }
        try:
            resp = requests.post(f"{AGENT_URL}/chat", json=payload, timeout=180)
            resp.raise_for_status()
            res = resp.json()
            vals = {"content": res["answer"], "charts": res.get("charts") or []}
        except requests.RequestException as e:
            vals = {"content": f"Không gọi được agent ({e}). Kiểm tra uvicorn đã chạy chưa.",
                    "charts": [], "error": True}
        reply = Message.create({"session_id": session.id, "role": "assistant", **vals})
        session.last_message_at = fields.Datetime.now()
        return {"session_id": session.id, "message": reply.read(FIELDS)[0]}
