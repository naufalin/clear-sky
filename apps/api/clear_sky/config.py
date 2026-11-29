import os


def database_url() -> str:
    return os.environ.get("DATABASE_URL", "postgresql+psycopg://127.0.0.1/clear_sky")


def openai_models() -> tuple[str, ...]:
    configured = os.environ.get("OPENAI_MODELS", "gpt-5.4-mini,gpt-5.4-nano")
    models = tuple(dict.fromkeys(model.strip() for model in configured.split(",") if model.strip()))
    if len(models) < 2 or any(len(model) > 128 for model in models):
        raise ValueError("Set OPENAI_MODELS to at least two distinct model IDs.")
    return models
