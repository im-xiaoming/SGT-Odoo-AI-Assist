# Win-probability API (port 8200): GNN served from the MLflow registry.
FROM python:3.11-slim
WORKDIR /app
COPY lead_mlops/requirements.txt .
# CPU build of torch keeps the image ~2 GB smaller than the CUDA one.
RUN pip install --no-cache-dir -r requirements.txt --extra-index-url https://download.pytorch.org/whl/cpu \
    -f https://data.pyg.org/whl/torch-2.8.0+cpu.html
COPY lead_mlops/ .
COPY odoo_addons/docker/fix_mlflow_paths.py /tmp/
RUN python /tmp/fix_mlflow_paths.py mlflow.db file:///C:/odoo_lead_sim/lead_mlops/ file:///app/
EXPOSE 8200
CMD ["uvicorn", "serve:app", "--app-dir", "src", "--host", "0.0.0.0", "--port", "8200"]
