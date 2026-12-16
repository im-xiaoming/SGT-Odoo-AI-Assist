import { Component, htmlEscape, markup, onWillStart, proxy, useProps } from "@odoo/owl";
import { ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { rpc } from "@web/core/network/rpc";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { standardActionServiceProps } from "@web/webclient/actions/action_plugin";
import { LeadAIChart } from "./chart";

// A Markdown table: header row, |---|---| separator, then body rows.
const TABLE = /^\|.*\|[ \t]*\r?\n\|[ \t:|-]+\|[ \t]*(?:\r?\n\|.*\|[ \t]*)*\r?\n?/gm;

function renderTable(block) {
    const [head, , ...rows] = block.trim().split(/\r?\n/);
    const tr = (line, tag) =>
        "<tr>" + line.trim().slice(1, -1).split("|").map((c) => `<${tag}>${c.trim()}</${tag}>`).join("") + "</tr>";
    return '<table class="table table-sm table-bordered w-auto my-1" style="white-space: normal">' +
        `<thead>${tr(head, "th")}</thead><tbody>${rows.map((r) => tr(r, "td")).join("")}</tbody></table>`;
}

/** Models answer in Markdown: escape everything, then render only tables and **bold**. */
function renderText(text) {
    return markup(htmlEscape(text).toString().replace(TABLE, renderTable).replace(/\*\*(.+?)\*\*/g, "<b>$1</b>"));
}

export class LeadAIChat extends Component {
    static template = "lead_ai.Chat";
    static components = { LeadAIChart };
    props = useProps(standardActionServiceProps);
    renderText = renderText;

    setup() {
        this.dialog = useService("dialog");
        // sessionId null = a new conversation, created on the server with the first question.
        this.state = proxy({ sessions: [], sessionId: null, messages: [], input: "", loading: false });
        onWillStart(async () => {
            this.state.sessions = await rpc("/lead_ai/sessions");
            if (this.state.sessions.length) {
                await this.open(this.state.sessions[0].id);
            }
        });
    }

    async open(sessionId) {
        if (this.state.loading) {
            return;
        }
        this.state.sessionId = sessionId;
        this.state.messages = await rpc("/lead_ai/history", { session_id: sessionId });
    }

    newChat() {
        if (!this.state.loading) {
            this.state.sessionId = null;
            this.state.messages = [];
        }
    }

    remove(session) {
        this.dialog.add(ConfirmationDialog, {
            body: `Xóa cuộc trò chuyện "${session.name}"? Không khôi phục được.`,
            confirm: async () => {
                await rpc("/lead_ai/delete", { session_id: session.id });
                this.state.sessions = this.state.sessions.filter((s) => s.id !== session.id);
                if (this.state.sessionId === session.id) {
                    this.newChat();
                }
            },
        });
    }

    async send() {
        const text = this.state.input.trim();
        if (!text || this.state.loading) {
            return;
        }
        this.state.messages.push({ role: "user", content: text, charts: [] });
        this.state.input = "";
        this.state.loading = true;
        try {
            const res = await rpc("/lead_ai/chat", { question: text, session_id: this.state.sessionId });
            this.state.messages.push(res.message);
            this.state.sessionId = res.session_id;
            this.state.sessions = await rpc("/lead_ai/sessions"); // new or reordered conversation
        } catch (e) {
            const msg = e.data?.message || e.message || String(e);
            this.state.messages.push({ role: "assistant", content: msg, charts: [], error: true });
        } finally {
            this.state.loading = false;
        }
    }

    onKeydown(ev) {
        if (ev.key === "Enter" && !ev.shiftKey) {
            ev.preventDefault();
            this.send();
        }
    }
}

registry.category("actions").add("lead_ai.chat", LeadAIChat);
