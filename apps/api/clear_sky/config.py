import os


def database_url() -> str:
    return os.environ.get("DATABASE_URL", "postgresql+psycopg://127.0.0.1/clear_sky")
