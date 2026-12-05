import os
import re
from urllib.parse import urlsplit

DEFAULT_PREVIEW_LIBRARY_HOSTS = ("cdn.jsdelivr.net", "cdnjs.cloudflare.com", "unpkg.com")
MAX_DAILY_REQUEST_LIMIT = 2_147_483_647
DNS_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", re.IGNORECASE | re.ASCII)


def database_url() -> str:
    return os.environ.get("DATABASE_URL", "postgresql+psycopg://127.0.0.1/clear_sky")


def request_limit(value: str) -> int:
    message = "Use a whole number from 0 to 2147483647 for the daily request limit."
    try:
        limit = int(value)
    except ValueError:
        raise ValueError(message) from None
    if not 0 <= limit <= MAX_DAILY_REQUEST_LIMIT:
        raise ValueError(message)
    return limit


def daily_request_limit() -> int:
    return request_limit(os.environ.get("CLEAR_SKY_DAILY_REQUEST_LIMIT", "100"))


def public_origin() -> str | None:
    value = os.environ.get("CLEAR_SKY_PUBLIC_ORIGIN", "").strip()
    if not value:
        return None
    url = urlsplit(value)
    if (
        url.scheme != "https"
        or not url.hostname
        or url.username is not None
        or url.path
        or url.query
        or url.fragment
        or value != f"https://{url.netloc}"
        or url.netloc != url.netloc.lower()
        or url.port == 443
    ):
        raise ValueError("Set CLEAR_SKY_PUBLIC_ORIGIN to the exact HTTPS origin without a path.")
    return value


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
