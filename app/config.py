from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    database_url: str = "postgresql+asyncpg://postgres@localhost:5432/freight_db"
    openai_api_key: str = ""
    llm_model: str = "gpt-4o-mini"
    log_level: str = "INFO"
    seed_data_path: str = "seed_data.json"
    confidence_approve_threshold: float = 85.0
    confidence_review_threshold: float = 60.0
    weight_tolerance: float = 0.05
    rate_tolerance: float = 0.05

    model_config = {"env_file": ".env", "extra": "ignore"}


settings = Settings()
