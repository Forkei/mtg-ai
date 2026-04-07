"""
CardParser: wraps the Gemini API call for oracle text -> effect schema JSON.

This is the single place all parsing goes through — tests, batch runner, and
any future one-off lookups all use this class.

Usage:
    from llm_parser.parser import CardParser

    parser = CardParser()               # loads .env automatically
    result = parser.parse(card_dict)    # returns dict or raises ParseError
"""

import json
import re
import time
from pathlib import Path

from dotenv import load_dotenv
import os

from google import genai
from google.genai import types

from llm_parser.prompt import SYSTEM_PROMPT, FEW_SHOT_EXAMPLES, build_user_message

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

ENV_PATH = Path(__file__).parent.parent.parent / ".env"   # MTG/.env

DEFAULT_MODEL = "gemini-2.0-flash"

# How long to wait between API calls in batch mode (seconds).
# gemini-2.0-flash free tier: 15 RPM -> 4s gap is safe. Paid: can lower.
BATCH_DELAY = 4.0


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------

class ParseError(Exception):
    """Raised when the model output can't be turned into valid schema JSON."""
    pass


# ---------------------------------------------------------------------------
# CardParser
# ---------------------------------------------------------------------------

class CardParser:
    """Parses MTG oracle text into effect schema JSON via Gemini."""

    def __init__(self, model: str = DEFAULT_MODEL):
        load_dotenv(ENV_PATH)
        api_key = os.environ.get("GEMINI_API_KEY")
        if not api_key:
            raise EnvironmentError(
                f"GEMINI_API_KEY not found. Add it to {ENV_PATH}"
            )
        self.client = genai.Client(api_key=api_key)
        self.model = model
        self._build_few_shot_contents()

    def _build_few_shot_contents(self):
        """Pre-build the few-shot Content objects (reused on every call)."""
        self._few_shot: list[types.Content] = []
        for msg in FEW_SHOT_EXAMPLES:
            role = "user" if msg["role"] == "user" else "model"
            self._few_shot.append(
                types.Content(role=role, parts=[types.Part(text=msg["content"])])
            )

    def parse(self, card: dict) -> dict:
        """
        Parse one card. Returns the full parsed dict (oracle_id, name, abilities).

        Args:
            card: dict with keys: oracle_id, name, mana_cost, type_line, oracle_text

        Returns:
            dict matching the effect schema top-level structure

        Raises:
            ParseError: if the model output isn't valid schema JSON after cleaning
        """
        user_text = build_user_message(
            oracle_id=card["oracle_id"],
            name=card["name"],
            mana_cost=card.get("mana_cost", ""),
            type_line=card.get("type_line", ""),
            oracle_text=card.get("oracle_text", ""),
        )

        contents = self._few_shot + [
            types.Content(role="user", parts=[types.Part(text=user_text)])
        ]

        response = self.client.models.generate_content(
            model=self.model,
            contents=contents,
            config=types.GenerateContentConfig(
                system_instruction=SYSTEM_PROMPT,
                temperature=0.0,
                max_output_tokens=1024,
            ),
        )

        raw = response.text.strip()
        cleaned = _extract_json(raw)

        try:
            parsed = json.loads(cleaned)
        except json.JSONDecodeError as e:
            raise ParseError(f"JSON decode failed for '{card['name']}': {e}\nRaw:\n{raw[:600]}")

        # Basic sanity check
        if "abilities" not in parsed:
            raise ParseError(f"Missing 'abilities' key for '{card['name']}'. Raw:\n{raw[:600]}")

        return parsed

    def parse_with_retry(self, card: dict, max_retries: int = 3,
                         delay: float = 5.0) -> dict:
        """
        parse() with exponential-backoff retry on transient errors.
        ParseError (bad model output) is not retried — only API errors are.
        """
        last_exc = None
        for attempt in range(max_retries):
            try:
                return self.parse(card)
            except ParseError:
                raise  # Don't retry bad output — return the error to the caller
            except Exception as e:
                last_exc = e
                wait = delay * (2 ** attempt)
                print(f"  [retry {attempt+1}/{max_retries}] {e} — waiting {wait:.0f}s")
                time.sleep(wait)
        raise last_exc


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _extract_json(text: str) -> str:
    """
    Strip markdown fences and inline comments so json.loads can parse the output.

    Handles:
    - ```json ... ``` fences
    - // line comments (Gemini/phi occasionally adds these)
    - Trailing commas before } or ] (common model mistake)
    """
    # Strip markdown fences
    text = text.strip()
    if text.startswith("```"):
        text = text[text.index("\n") + 1:]
    if text.endswith("```"):
        text = text[:text.rindex("```")]
    text = text.strip()

    # Remove // line comments (keep the content before the comment on the same line)
    text = re.sub(r"//[^\n]*", "", text)

    # Remove trailing commas before } or ]
    text = re.sub(r",\s*([\}\]])", r"\1", text)

    return text.strip()
