import os
import unittest
from unittest.mock import patch

from clear_sky.config import openai_models


class OpenAIModelsTests(unittest.TestCase):
    def test_defaults_to_luna(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(openai_models(), ("gpt-6-luna", "gpt-5.4-mini", "gpt-5.4-nano"))

    def test_respects_configured_model_order(self) -> None:
        with patch.dict(os.environ, {"OPENAI_MODELS": "gpt-5.4-mini,gpt-6-luna"}):
            self.assertEqual(openai_models(), ("gpt-5.4-mini", "gpt-6-luna"))
