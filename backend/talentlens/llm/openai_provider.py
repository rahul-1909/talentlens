"""Optional OpenAI adapter, for organisations that already standardise on OpenAI.

Kept in its own module so the default (Anthropic) path has no OpenAI dependency.
"""

from __future__ import annotations

from talentlens.llm.providers import LLMError, Usage


class OpenAIProvider:
    name = "openai"

    def __init__(self, api_key: str | None, timeout_s: float, max_retries: int):
        import openai

        self._openai = openai
        self._client = openai.OpenAI(api_key=api_key, timeout=timeout_s, max_retries=max_retries)

    def complete(self, *, model, system, user, schema, max_tokens):
        o = self._openai
        try:
            response = self._client.beta.chat.completions.parse(
                model=model,
                max_completion_tokens=max_tokens,
                messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
                response_format=schema,
            )
        except (o.RateLimitError, o.APITimeoutError, o.APIConnectionError) as exc:
            raise LLMError(f"openai transient: {type(exc).__name__}") from exc
        except o.APIStatusError as exc:
            raise LLMError(f"openai {exc.status_code}", transient=exc.status_code >= 500) from exc
        message = response.choices[0].message
        if message.refusal or message.parsed is None:
            raise LLMError("model declined or returned no structured output", transient=False)
        u = response.usage
        return message.parsed, Usage(u.prompt_tokens if u else 0, u.completion_tokens if u else 0)
