import logging
import os

from openai import AsyncOpenAI

from clear_sky.config import openai_models
from clear_sky.generation import DeterministicProvider, GenerationProvider
from clear_sky.openai_provider import OpenAIProvider


def configured_provider(
    library_hosts: tuple[str, ...], *, name: str | None = None, discover_models: bool = False
) -> GenerationProvider:
    if name is None:
        name = os.environ.get("CLEAR_SKY_PROVIDER", "deterministic")
    if name == "deterministic":
        return DeterministicProvider()
    if name != "openai":
        raise ValueError("Set CLEAR_SKY_PROVIDER to deterministic or openai.")
    key = os.environ.get("OPENAI_API_KEY")
    if not key:
        raise ValueError("Set OPENAI_API_KEY to use the OpenAI provider.")
    models = openai_models(discover=discover_models)
    logging.getLogger("openai").setLevel(logging.WARNING)
    return OpenAIProvider(
        AsyncOpenAI(api_key=key, base_url="https://api.openai.com/v1", max_retries=0),
        models,
        library_hosts=library_hosts,
    )
