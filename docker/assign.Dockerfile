# Salesperson suggestion API (port 8300).
FROM python:3.11-slim
WORKDIR /app
COPY lead_assign/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY lead_assign/ .
# Training reads ../lead_mlops/data/raw, as in the repo layout.
COPY lead_mlops/data/raw /lead_mlops/data/raw
COPY odoo_addons/docker/fix_mlflow_paths.py /tmp/
RUN python /tmp/fix_mlflow_paths.py mlflow.db file:///C:/odoo_lead_sim/lead_assign/ file:///app/
EXPOSE 8300
CMD ["uvicorn", "serve:app", "--app-dir", "src", "--host", "0.0.0.0", "--port", "8300"]
