# Lead AI chatbot for Odoo

Chat with your CRM leads inside Odoo. Ask stuff like "which source wins the most?" or "chart leads per quarter in 2024".

- `lead_ai/`: Odoo addon (chat UI with sessions, at CRM → AI Assistant). Talks to the agent API.
- `lead_assign/`: Odoo addon that suggests a salesperson for each lead. Needs the `lead_assign` API on port 8300 (separate project).
- `lead_agent/`: the agent API. Ollama + LangGraph, with Odoo tools served over MCP. Not an Odoo addon.

Built on Odoo 20.

## Setup

1. Add this folder to `addons_path` in `odoo.conf`, restart Odoo, then install **Lead AI Assistant** from Apps.
2. Pull the model: `ollama pull qwen3.5:4b`
3. Install the agent deps:
   ```
   pip install -r lead_agent/requirements.txt
   ```
4. Create `odoo_conn.json` next to this README (it's gitignored, don't commit it):
   ```json
   {"url": "http://localhost:8069", "db": "your_db", "login": "admin", "key": "your_odoo_api_key"}
   ```

## Run

```
cd lead_agent
uvicorn api:app --host 127.0.0.1 --port 8100
```

Settings (model, context size, cache...) are in `lead_agent/config.py`. Chat history and memory go to `lead_agent/data/`.

Or run the agent and both ML APIs (`lead_mlops` 8200, `lead_assign` 8300) from Docker Hub, no Python setup needed. Odoo and Ollama stay on the host; `odoo_conn.json` (step 4) is mounted, not baked in:

```
./run.sh docker-up      # pull nguyenminh079/lead-{agent,mlops,assign} and start them on 127.0.0.1
./run.sh docker-logs
./run.sh docker-down
```

To change image tag, ports, Odoo/Ollama URLs or timezone: `cp .env.example .env` and edit `.env`.

`./run.sh` with no argument lists the other commands (local runs, training, MLflow UI). Images are built from the full project folder (this repo next to `lead_mlops/` and `lead_assign/`) with `docker compose build`; see `docker/`.

## Notes

- Win-probability answers need the `lead_mlops` API running on port 8200 (separate repo).
- The agent uses the API key from `odoo_conn.json`, so it can read anything that user can. The menu is limited to sales managers.
- Small model, so it sometimes picks the wrong tool or words things oddly.
