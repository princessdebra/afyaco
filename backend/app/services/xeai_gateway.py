import httpx

from app.core.config import settings


class XeAIGatewayError(Exception):
    """Raised when the XeAI Gateway is unreachable or returns a bad response.
    Callers decide what to show the member — never let this bubble up as a
    raw 500, since a member mid wellness-conversation needs a graceful,
    human-sounding fallback, not a stack trace.
    """


def _headers() -> dict:
    if not settings.xeai_gateway_api_key:
        raise XeAIGatewayError(
            "XEAI_GATEWAY_API_KEY is not set — get a real key from the gateway admin "
            "and put it in the devserver's .env (never pasted into chat)."
        )
    return {"Authorization": f"Bearer {settings.xeai_gateway_api_key}"}


async def chat_completion(
    messages: list[dict],
    *,
    tools: list[dict] | None = None,
    reasoning_effort: str = "low",
    max_tokens: int = 1024,
    temperature: float = 0.4,
    model: str | None = None,
) -> dict:
    """Thin REST call to the gateway's OpenAI-compatible /chat/completions.
    Returns the raw `choices[0].message` dict (may contain `tool_calls`).
    gpt-oss-20b is a reasoning model that spends part of max_tokens on hidden
    chain-of-thought before the visible answer — keep max_tokens generous.
    """
    body: dict = {
        "model": model or settings.xeai_chat_model,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": temperature,
        "extra_body": {"reasoning_effort": reasoning_effort},
    }
    if tools:
        body["tools"] = tools
        body["tool_choice"] = "auto"

    try:
        async with httpx.AsyncClient(timeout=60.0) as client:
            resp = await client.post(
                f"{settings.xeai_gateway_base_url}/chat/completions",
                headers=_headers(),
                json=body,
            )
            resp.raise_for_status()
            data = resp.json()
    except httpx.HTTPError as exc:
        raise XeAIGatewayError("The wellness assistant is temporarily unavailable") from exc

    choices = data.get("choices") or []
    if not choices:
        raise XeAIGatewayError("The wellness assistant returned an empty response")
    return choices[0]["message"]


async def embed(text: str) -> list[float]:
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(
                f"{settings.xeai_gateway_base_url}/embeddings",
                headers=_headers(),
                json={"model": settings.xeai_embed_model, "input": text},
            )
            resp.raise_for_status()
            data = resp.json()
    except httpx.HTTPError as exc:
        raise XeAIGatewayError("The wellness assistant's search is temporarily unavailable") from exc

    rows = data.get("data") or []
    if not rows:
        raise XeAIGatewayError("The embedding service returned an empty response")
    return rows[0]["embedding"]
