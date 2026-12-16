import json
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=2)
def translator(language):
    messages = {}
    if language == "nl":
        messages = json.loads((Path(__file__).parent / "locales" / "nl.json").read_text(
            encoding="utf-8"
        ))
    return lambda message: messages.get(message, message)
