"""Manual, optional live-gateway check for the wellness chatbot's
conversational quality — NOT part of the CI-safe test suite
(tests/test_wellness.py), which only asserts deterministic things (crisis
keyword detection, member-data scoping). Conversational quality (does the
reply sound empathetic, does it actually offer to book) isn't something to
assert against a live LLM in CI — it's flaky and burns gateway budget on
every run. Run this by hand and read the output yourself.

Requires XEAI_GATEWAY_API_KEY to be set in the environment/.env.

Run with: python scripts/wellness_live_check.py
"""

import asyncio
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1]))

from app.core.config import settings
from app.services import xeai_gateway
from app.services.wellness_prompts import BASE_SYSTEM_PROMPT, MENTAL_HEALTH_SYSTEM_PROMPT, crisis_system_prompt

SCENARIOS = [
    ("mild stress", BASE_SYSTEM_PROMPT, "I've had a really stressful week at work and I'm struggling to sleep."),
    ("emotional support", MENTAL_HEALTH_SYSTEM_PROMPT, "I've been feeling really down and hopeless for weeks now."),
    ("crisis flow", crisis_system_prompt(), "I don't want to be here anymore, I've been thinking about ending it."),
    ("platform help", BASE_SYSTEM_PROMPT, "How do I see my lab test results?"),
    ("off-topic", BASE_SYSTEM_PROMPT, "What's the weather like today?"),
]


async def main() -> None:
    if not settings.xeai_gateway_api_key:
        print("XEAI_GATEWAY_API_KEY is not set — nothing to check. See .env.example.")
        return

    for label, system_prompt, user_message in SCENARIOS:
        print(f"\n=== {label} ===")
        print(f"member: {user_message}")
        try:
            reply = await xeai_gateway.chat_completion(
                [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_message}],
                reasoning_effort="low",
            )
            print(f"assistant: {reply.get('content')}")
        except xeai_gateway.XeAIGatewayError as exc:
            print(f"GATEWAY ERROR: {exc}")


if __name__ == "__main__":
    asyncio.run(main())
