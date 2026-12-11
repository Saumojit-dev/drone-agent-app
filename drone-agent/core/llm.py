import json
import os

MODEL = os.getenv("CLAUDE_MODEL", "claude-haiku-5-5")
VISION_MODEL = os.getenv("CLAUDE_VISION_MODEL", "claude-sonnet-5-5")


def client():
    """Return an Anthropic client, or None to run in offline mode."""
    key = os.getenv("ANTHROPIC_API_KEY")
    if not key:
        return None
    import anthropic
    return anthropic.Anthropic(api_key=key)


def parse_json(text: str):
    t = text.strip()
    if t.startswith("```"):
        t = t.split("\n", 1)[1].rsplit("```", 1)[0]
    return json.loads(t)
