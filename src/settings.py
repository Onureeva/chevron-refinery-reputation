"""Paths and secrets shared by all scripts.

Secrets (API keys) are never stored in code. get_secret() looks for them in this order:
  1. environment variables
  2. a local .env file in the project root (see .env.example)
  3. Google Colab Secrets - only when this code runs inside the notebook kernel itself.
     Scripts started with `!python` cannot read Colab Secrets: copy them into
     environment variables first (see the "Load API keys" cell in notebooks/run_in_colab.ipynb).
"""
import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = PROJECT_ROOT / "data"
RAW_DIR = DATA_DIR / "raw"            # scraped texts and comments: kept out of git
PROCESSED_DIR = DATA_DIR / "processed"  # aggregated outputs: safe to publish
for d in (RAW_DIR, PROCESSED_DIR):
    d.mkdir(parents=True, exist_ok=True)

try:
    from dotenv import load_dotenv
    load_dotenv(PROJECT_ROOT / ".env")
except ImportError:
    pass


def get_secret(name: str) -> str:
    value = os.environ.get(name)
    if value:
        return value
    colab_reason = ""
    try:
        from google.colab import userdata  # only available inside Colab
        value = userdata.get(name)
        if value:
            return value
    except ImportError:
        pass
    except Exception as e:  # SecretNotFoundError / NotebookAccessError
        colab_reason = f" Colab says: {e.__class__.__name__}."
    raise RuntimeError(
        f"Missing secret {name}.{colab_reason} Add it to .env (local) or to Colab Secrets "
        "with 'Notebook access' switched on (Colab). See README.md -> 'API keys'."
    )
