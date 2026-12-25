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

// Context levels: reply length cap, Ollama context window, recent messages the model reads.
const LEVELS = [
    { key: "low", label: "Thấp", hint: "Nhanh, ít tốn tài nguyên; nhớ 10 tin gần nhất, trả lời ngắn.",
      max_output_tokens: 1024, context_window: 8000, max_messages: 10 },
    { key: "medium", label: "Vừa", hint: "Cân bằng (mặc định); nhớ 30 tin gần nhất.",
      max_output_tokens: 4096, context_window: 32000, max_messages: 30 },
    { key: "high", label: "Cao", hint: "Nhớ 60 tin, trả lời không giới hạn độ dài; chậm hơn và tốn RAM/token hơn.",
      max_output_tokens: -1, context_window: 64000, max_messages: 60 },
];

export class LeadAIChat extends Component {
    static template = "lead_ai.Chat";
    static components = { LeadAIChart };
    props = useProps(standardActionServiceProps);
    renderText = renderText;

    setup() {
        this.dialog = useService("dialog");
        // sessionId null = a new conversation, created on the server with the first question.
        this.state = proxy({
            sessions: [], sessionId: null, messages: [], input: "", loading: false,
            // settings panel: apiKey null = keep the saved key
            showSettings: false, settings: null, apiKey: null,
            ctx: null, contextStartId: 0,
        });
        onWillStart(async () => {
            this.state.settings = await rpc("/lead_ai/settings");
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
        const res = await rpc("/lead_ai/history", { session_id: sessionId });
        this.state.messages = res.messages;
        this.state.contextStartId = res.context_start_id;
        await this.loadContext();
    }

    async loadContext() {
        this.state.ctx = this.state.sessionId
            ? await rpc("/lead_ai/context", { session_id: this.state.sessionId })
            : null;
    }

    get modelLabel() {
        const s = this.state.settings;
        return s ? (s.model || s.models.default || "mặc định") + (s.provider === "openai" ? " (API)" : " (Ollama)") : "";
    }

    /** Share of the Ollama context window the last call used, or null when unknown. */
    get ctxPercent() {
        const s = this.state.settings, ctx = this.state.ctx;
        const win = s?.provider === "ollama" ? (s.context_window || 32000) : 0; // 32000 = agent's config.py default
        return win && ctx?.tokens != null ? Math.min(100, Math.round((100 * ctx.tokens) / win)) : null;
    }

    levels = LEVELS;

    /** Level matching the saved numbers; all zeros = agent defaults = medium. */
    get level() {
        const s = this.state.settings;
        if (!s.max_output_tokens && !s.context_window && !s.max_messages) {
            return "medium";
        }
        return LEVELS.find((l) => l.max_output_tokens === s.max_output_tokens &&
            l.context_window === s.context_window && l.max_messages === s.max_messages)?.key;
    }

    get levelHint() {
        return LEVELS.find((l) => l.key === this.level)?.hint || "Tùy chỉnh";
    }

    setLevel(key) {
        const { max_output_tokens, context_window, max_messages } = LEVELS.find((l) => l.key === key);
        Object.assign(this.state.settings, { max_output_tokens, context_window, max_messages });
    }

    toggleSettings() {
        this.state.showSettings = !this.state.showSettings;
    }

    setKey(ev) {
        this.state.apiKey = ev.target.value || null;
    }

    removeKey() {
        this.state.apiKey = "";
        return this.saveSettings();
    }

    ctxText(key) {
        const v = this.state.ctx[key];
        return v === null || v === undefined ? "?" : v;
    }

    async saveSettings() {
        const { models, has_key, ...values } = this.state.settings;
        this.state.settings = await rpc("/lead_ai/settings/save", { values: { ...values, api_key: this.state.apiKey } });
        this.state.apiKey = null;
        this.state.showSettings = false;
    }

    async contextAction(kind) {
        const run = async () => {
            this.state.loading = true;
            try {
                this.state.ctx = await rpc(`/lead_ai/context/${kind}`, { session_id: this.state.sessionId });
                this.state.contextStartId = this.state.messages.at(-1)?.id || 0;
            } finally {
                this.state.loading = false;
            }
        };
        if (kind === "compact") {
            return run();
        }
        this.dialog.add(ConfirmationDialog, {
            body: "Trợ lý sẽ quên nội dung trước đó của cuộc trò chuyện này (tin nhắn vẫn hiển thị). Tiếp tục?",
            confirm: run,
        });
    }

    newChat() {
        if (!this.state.loading) {
            this.state.sessionId = null;
            this.state.messages = [];
            this.state.ctx = null;
            this.state.contextStartId = 0;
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
            await this.loadContext();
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
