import os
from pydantic_settings import BaseSettings

class Settings(BaseSettings):
    pg_dsn: str = os.environ.get("HANSARD_PG_DSN", "host=localhost port=5433 dbname=hansard user=hansard_svc password=hansard_dev")
    embed_url: str = "http://localhost:8080/v1/embeddings"
    embed_model: str = "bge-large-en-v1.5"
    llm_model: str = "qwen3:4b"
    rag_rate_limit_seconds: float = 5.0
    debug: bool = False

    model_config = {"env_file": "web/.env"}

settings = Settings()
