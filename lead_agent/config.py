"""Settings for the lead agent. Edit here, then restart uvicorn. URLs/paths can be overridden by env (Docker)."""
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA_DIR = HERE / "data"  # all SQLite files live here
DATA_DIR.mkdir(exist_ok=True)

# --- Model (Ollama) ---
MODEL = "qwen3.5:4b"
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434")
TEMPERATURE = 0          # 0 = stable answers, best for numbers
MAX_OUTPUT_TOKENS = -1  # caps each reply; None or -1 = no limit (a small model may then loop for minutes)
CONTEXT_WINDOW = 32000  # tokens the model reads + writes per call; Ollama defaults to 4096, which cut replies off
MAX_CONTEXT_MESSAGES = 30  # recent messages the model sees; older ones stay saved

# --- Memory (SQLite files) ---
CHECKPOINT_DB = DATA_DIR / "agent_checkpoints.sqlite"  # conversation memory per thread
STORE_DB = DATA_DIR / "agent_store.sqlite"          # long-term memory per user

# --- Query cache ---
CACHE_DB = DATA_DIR / "query_cache.sqlite"
CACHE_TTL = 15 * 60  # seconds a cached CRM result stays valid

# --- Odoo connection (url, db, login, API key) ---
ODOO_URL = os.environ.get("ODOO_URL")  # e.g. http://host.docker.internal:8069; default = url in the conn file
ODOO_CONN_FILE = Path(os.environ.get("ODOO_CONN_FILE", HERE.parent / "odoo_conn.json"))

# --- Win-probability model (lead_mlops API) ---
ML_API_URL = os.environ.get("ML_API_URL", "http://127.0.0.1:8200")
