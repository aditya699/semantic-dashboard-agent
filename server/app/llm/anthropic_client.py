"""Claude, behind :class:`app.llm.base.LLM`: one Messages API call per agent turn.

Not run against the live API from the machine this was built on (no key there); see the
README's "What is and is not tested". Things worth knowing if you change it:

* The system prompt and the tool list are identical for every user and every turn, so
  they are marked for prompt caching: the semantic catalog is paid for once, not per call.
* The assistant's ``response.content`` goes back into the conversation unchanged
  (thinking blocks included), which the API needs for multi-turn tool use.
* ``ANTHROPIC_FALLBACKS=default`` turns on server-side fallback: if the model declines a
  request for policy reasons, the API retries it on a fallback model in the same call.
"""

from __future__ import annotations

import logging

import anthropic

from app.core.errors import LLMError
from app.llm.base import Turn

logger = logging.getLogger(__name__)

MAX_TOKENS = 16000
FALLBACK_BETA = "server-side-fallback-2026-07-01"


class AnthropicLLM:
    name = "anthropic"

    def __init__(
        self,
        *,
        model: str,
        effort: str = "medium",
        fallbacks: str = "default",
        api_key: str | None = None,
    ) -> None:
        # api_key=None lets the SDK find credentials itself: ANTHROPIC_API_KEY, or a
        # profile from `ant auth login`.
        self._client = anthropic.Anthropic(api_key=api_key)
        self.model = model
        self._effort = effort
        self._fallbacks = fallbacks.strip()

    def create(self, *, system: str, tools: list[dict], messages: list[dict]) -> Turn:
        cached_tools = [*tools[:-1], {**tools[-1], "cache_control": {"type": "ephemeral"}}]
        kwargs = {
            "model": self.model,
            "max_tokens": MAX_TOKENS,
            "system": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            "tools": cached_tools,
            "messages": messages,
            "output_config": {"effort": self._effort},
        }
        try:
            if self._fallbacks:
                response = self._client.beta.messages.create(
                    **kwargs, betas=[FALLBACK_BETA], fallbacks=self._fallbacks
                )
            else:
                response = self._client.messages.create(**kwargs)
        except anthropic.AuthenticationError as exc:
            raise LLMError(
                "Anthropic rejected the credentials. Run `ant auth login` or set "
                "ANTHROPIC_API_KEY in server/.env, or set LLM=fake for the offline demo."
            ) from exc
        except anthropic.RateLimitError as exc:
            raise LLMError("Rate limited by Anthropic; try again in a minute.") from exc
        except anthropic.APIStatusError as exc:
            raise LLMError(f"Anthropic API error {exc.status_code}: {exc.message}") from exc
        except anthropic.APIConnectionError as exc:
            raise LLMError("Could not reach the Anthropic API; check your network.") from exc

        usage = response.usage
        logger.info(
            "%s: %s in (%s cached) / %s out tokens, stop=%s",
            response.model,
            usage.input_tokens,
            usage.cache_read_input_tokens,
            usage.output_tokens,
            response.stop_reason,
        )
        return Turn(
            content=list(response.content),
            stop_reason=response.stop_reason or "end_turn",
            model=response.model,
            usage={"input": usage.input_tokens, "output": usage.output_tokens},
        )
