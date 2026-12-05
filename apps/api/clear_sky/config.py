import os
import re

DEFAULT_PREVIEW_LIBRARY_HOSTS = ("cdn.jsdelivr.net", "cdnjs.cloudflare.com", "unpkg.com")
DNS_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", re.IGNORECASE | re.ASCII)


def database_url() -> str:
    return os.environ.get("DATABASE_URL", "postgresql+psycopg://127.0.0.1/clear_sky")


def openai_models(*, discover: bool = False) -> tuple[str, ...]:
    configured = os.environ.get("OPENAI_MODELS", "").strip()
    if not configured:
        return () if discover else ("gpt-6-luna", "gpt-5.4-mini", "gpt-5.4-nano")
    models = tuple(dict.fromkeys(model.strip() for model in configured.split(",") if model.strip()))
    if len(models) < 2 or any(len(model) > 128 for model in models):
        raise ValueError("Set OPENAI_MODELS to at least two distinct model IDs.")
    return models


def preview_library_hosts() -> tuple[str, ...]:
    value = os.environ.get("CLEAR_SKY_PREVIEW_EXTRA_LIBRARY_HOSTS", "")
    hosts = list(DEFAULT_PREVIEW_LIBRARY_HOSTS)
    for part in value.split(","):
        host = part.strip()
        if not host:
            continue
        labels = host.split(".")
        if (
            len(host) > 253
            or len(labels) < 2
            or labels[-1].isdigit()
            or any(DNS_LABEL.fullmatch(label) is None for label in labels)
        ):
            raise ValueError(
                "Use comma-separated DNS hostnames in CLEAR_SKY_PREVIEW_EXTRA_LIBRARY_HOSTS."
            )
        hosts.append(host.lower())
    return tuple(dict.fromkeys(hosts))
