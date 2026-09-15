import os
from pydantic_settings import BaseSettings

class Settings(BaseSettings):
    pg_dsn: str = "host=localhost port=5433 dbname=hansard user=hansard_svc password=hansard_dev"
    embed_url: str = "http://localhost:8080/v1/embeddings"
    embed_model: str = "bge-large-en-v1.5"
    llm_model: str = "qwen3:4b"
    rag_rate_limit_seconds: float = 5.0
    debug: bool = False
    slack_webhook_url: str = ""  # empty = alerting disabled
    # False sends Content-Security-Policy-Report-Only; true enforces the same
    # policy. Default off so a deploy can never break the UI on a CSP the real
    # browser has not been watched against yet. See web/app/csp.py.
    csp_enforce: bool = False

    model_config = {"env_file": "web/.env", "env_prefix": "HANSARD_"}

settings = Settings()
