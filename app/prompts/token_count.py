"""Approximate prompt token counts with an explicit tokenizer fallback."""

from __future__ import annotations

from collections.abc import Sequence
from typing import TypedDict

import tiktoken


class PromptMessage(TypedDict):
    role: str
    content: str


def count_prompt_tokens(
    messages: Sequence[PromptMessage], model: str
) -> tuple[int, str, bool]:
    """Count message text tokens; return count, encoding name, and mapping accuracy.

    The count excludes Responses API framing and the structured-output JSON schema.
    """
    try:
        encoding = tiktoken.encoding_for_model(model)
        model_mapping_exact = True
    except KeyError:
        # The configured GPT-6 Luna model is not necessarily mapped by tiktoken yet.
        # o200k_base is an explicit approximation, not a claim about its exact tokenizer.
        encoding = tiktoken.get_encoding("o200k_base")
        model_mapping_exact = False

    token_count = sum(
        len(encoding.encode(message["content"], disallowed_special=()))
        for message in messages
    )
    return token_count, encoding.name, model_mapping_exact
