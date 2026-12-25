#!/usr/bin/env bash
# Start one component of the project. Usage: ./run.sh <component>   (Git Bash)
set -euo pipefail
REPO="$(cd "$(dirname "$0")" && pwd)"  # this repo (odoo_addons)
ROOT="$(dirname "$REPO")"                # project folder: .venv, lead_mlops, lead_assign
BIN="$ROOT/.venv/Scripts"

case "${1:-}" in
  agent)        cd "$ROOT/odoo_addons/lead_agent" && exec "$BIN/uvicorn" api:app --host 127.0.0.1 --port 8100 ;;
  score-api)    cd "$ROOT/lead_mlops"  && exec "$BIN/uvicorn" serve:app --app-dir src --host 127.0.0.1 --port 8200 ;;
  assign-api)   cd "$ROOT/lead_assign" && exec "$BIN/uvicorn" serve:app --app-dir src --host 127.0.0.1 --port 8300 ;;
  mcp)          exec "$BIN/python" "$ROOT/odoo_addons/lead_agent/odoo_mcp_server.py" ;;  # stdio, normally started by Claude
  score-train)  cd "$ROOT/lead_mlops"  && exec "$BIN/dvc" repro ;;
  assign-train) cd "$ROOT/lead_assign" && exec "$BIN/dvc" repro ;;
  score-mlflow) cd "$ROOT/lead_mlops"  && exec "$BIN/mlflow" ui --backend-store-uri sqlite:///mlflow.db --port 5000 ;;
  assign-mlflow) cd "$ROOT/lead_assign" && exec "$BIN/mlflow" ui --backend-store-uri sqlite:///mlflow.db --port 5001 ;;
  ollama)       exec ollama serve ;;
  odoo)         net start odoo-server-20.0 ;;  # needs an Admin terminal
  # Same three APIs from the Docker Hub images (needs odoo_conn.json next to this file; Odoo + Ollama stay on the host).
  docker-up)    cd "$REPO" && docker compose pull && exec docker compose up -d --no-build ;;
  docker-down)  cd "$REPO" && exec docker compose down ;;
  docker-logs)  cd "$REPO" && exec docker compose logs -f --tail 50 ;;
  all)          # the three HTTP services in background; Ctrl+C stops them all
                trap 'kill 0' EXIT
                "$0" score-api & "$0" assign-api & "$0" agent &
                wait ;;
  status)
    for p in 8069 11434 8100 8200 8300; do
      printf '%-6s %s\n' "$p" "$(curl -s -o /dev/null -m 3 -w '%{http_code}' "http://127.0.0.1:$p/" || true)"
    done ;;
  *)
    echo "usage: $0 {agent|score-api|assign-api|all|docker-up|docker-down|docker-logs|mcp|score-train|assign-train|score-mlflow|assign-mlflow|ollama|odoo|status}"
    exit 1 ;;
esac
