# Chat agent API (port 8100) + the odoo-crm MCP server it starts over stdio.
FROM python:3.11-slim
RUN apt-get update && apt-get install -y --no-install-recommends tzdata && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY odoo_addons/lead_agent/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt tzdata
COPY odoo_addons/lead_agent/ .
# Odoo connection (url, db, login, API key) is mounted at runtime, never baked in.
ENV ODOO_CONN_FILE=/run/secrets/odoo_conn.json \
    OLLAMA_URL=http://host.docker.internal:11434 \
    ML_API_URL=http://lead-mlops:8200
VOLUME /app/data
EXPOSE 8100
CMD ["uvicorn", "api:app", "--host", "0.0.0.0", "--port", "8100"]
