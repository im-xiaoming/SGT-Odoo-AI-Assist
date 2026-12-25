import requests

from odoo import fields, http
from odoo.exceptions import AccessError, MissingError, UserError
from odoo.http import request

AGENT_URL = "http://127.0.0.1:8100"
HISTORY_LIMIT = 20  # messages sent only to rebuild a thread the agent lost on restart
FIELDS = ["role", "content", "charts", "error"]
SETTINGS = ["provider", "model", "base_url", "max_output_tokens", "context_window", "max_messages"]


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

    def _llm(self):
        s = request.env["lead_ai.settings"].mine()
        return {**s.read(SETTINGS)[0], "api_key": s.api_key or "", "model": s.model or "", "base_url": s.base_url or ""}

    def _history(self, session):
        """Messages since the context was last cleared/summarized, for rebuilding a lost agent thread."""
        past = session.message_ids.filtered(lambda m: not m.error and m.id > session.context_start_id)[-HISTORY_LIMIT:]
        seed = [{"role": "user", "content": f"Summary of our earlier conversation:\n{session.context_summary}"},
                {"role": "assistant", "content": "OK."}] if session.context_summary else []
        return seed + [{"role": m.role, "content": m.content} for m in past]

    def _agent(self, method, path, **kw):
        try:
            resp = requests.request(method, f"{AGENT_URL}{path}", timeout=180, **kw)
            resp.raise_for_status()
            return resp.json()
        except requests.RequestException as e:
            raise UserError(f"Không gọi được agent ({e}). Kiểm tra uvicorn đã chạy chưa.") from e

    @http.route("/lead_ai/sessions", type="jsonrpc", auth="user")
    def sessions(self):
        return self._sessions().read(["name"])

    @http.route("/lead_ai/history", type="jsonrpc", auth="user")
    def history(self, session_id):
        session = self._session(session_id)
        return {"messages": session.message_ids.read(FIELDS), "context_start_id": session.context_start_id}

    @http.route("/lead_ai/delete", type="jsonrpc", auth="user")
    def delete(self, session_id):
        self._session(session_id).unlink()
        try:  # also drop the agent's saved thread; if the agent is down, it just stays in its DB
            requests.delete(f"{AGENT_URL}/threads/odoo-{session_id}", timeout=10)
        except requests.RequestException:
            pass
        return True

    # --- Model settings ---

    @http.route("/lead_ai/settings", type="jsonrpc", auth="user")
    def settings(self):
        self._sessions()  # access check
        s = request.env["lead_ai.settings"].mine()
        try:
            models = requests.get(f"{AGENT_URL}/models", timeout=5).json()
        except (requests.RequestException, ValueError):
            models = {"ollama": [], "default": ""}
        # The key never goes back to the browser; the form only shows whether one is saved.
        return {**s.read(SETTINGS)[0], "has_key": bool(s.api_key), "models": models}

    @http.route("/lead_ai/settings/save", type="jsonrpc", auth="user")
    def settings_save(self, values):
        self._sessions()
        vals = {k: values[k] for k in SETTINGS if k in values}
        if values.get("api_key") is not None:  # None = keep, "" = remove
            vals["api_key"] = values["api_key"].strip()
        request.env["lead_ai.settings"].mine().write(vals)
        return self.settings()

    # --- Context manager ---

    @http.route("/lead_ai/context", type="jsonrpc", auth="user")
    def context(self, session_id):
        session = self._session(session_id)
        try:
            usage = requests.get(f"{AGENT_URL}/threads/odoo-{session.id}/context", timeout=10).json()
        except (requests.RequestException, ValueError):
            usage = {"messages": None, "tokens": None}  # agent down: UI shows "?"
        return {**usage, "summary": session.context_summary or ""}

    @http.route("/lead_ai/context/clear", type="jsonrpc", auth="user")
    def context_clear(self, session_id):
        session = self._session(session_id)
        self._agent("DELETE", f"/threads/odoo-{session.id}")
        session.write({"context_start_id": session.message_ids[-1:].id or 0, "context_summary": False})
        return self.context(session_id)

    @http.route("/lead_ai/context/compact", type="jsonrpc", auth="user")
    def context_compact(self, session_id):
        session = self._session(session_id)
        res = self._agent("POST", f"/threads/odoo-{session.id}/compact",
                          json={"llm": self._llm(), "history": self._history(session)})
        session.write({"context_start_id": session.message_ids[-1:].id or 0, "context_summary": res["summary"]})
        return self.context(session_id)

    @http.route("/lead_ai/chat", type="jsonrpc", auth="user")
    def chat(self, question, session_id=None):
        if session_id:
            session = self._session(session_id)
        else:
            self._sessions()  # access check
            session = request.env["lead_ai.session"].create({"name": question[:60]})
        history = self._history(session)
        Message = request.env["lead_ai.message"]
        Message.create({"session_id": session.id, "role": "user", "content": question})
        payload = {
            "thread_id": f"odoo-{session.id}",  # keep in sync with delete()
            "user_id": str(request.env.uid),
            "question": question,
            "history": history,
            "llm": self._llm(),
        }
        try:
            resp = requests.post(f"{AGENT_URL}/chat", json=payload, timeout=180)
            resp.raise_for_status()
            res = resp.json()
            vals = {"content": res["answer"], "charts": res.get("charts") or []}
        except requests.RequestException as e:
            vals = {"content": f"Không gọi được agent ({e}). Kiểm tra uvicorn đã chạy chưa, model và API key có đúng không.",
                    "charts": [], "error": True}
        reply = Message.create({"session_id": session.id, "role": "assistant", **vals})
        session.last_message_at = fields.Datetime.now()
        return {"session_id": session.id, "message": reply.read(FIELDS)[0]}
