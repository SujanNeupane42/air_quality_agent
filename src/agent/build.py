import os
import re

from pydantic import BaseModel, Field
from aws_bedrock_token_generator import provide_token
from pydantic_ai import Agent, UsageLimits, ModelRetry
from pydantic_ai.messages import ModelRequest, ModelResponse, RetryPromptPart, ToolCallPart
from pydantic_ai.capabilities import ProcessHistory, PrepareTools
from pydantic_ai.models.bedrock_mantle import BedrockMantleResponsesModel, BedrockMantleProvider
from pydantic_ai.profiles.openai import openai_model_profile
from pydantic_ai.models.openai import OpenAIChatModel, OpenAIResponsesModelSettings
from pydantic_ai.providers.openai import OpenAIProvider
from pydantic_ai.settings import ModelSettings

from .. import config
from ..conversation import current
from ..tools import TOOLS
from ..prompt.build import instructions
from .prices import apply_custom_prices


class KeptVar(BaseModel):
    name: str    = Field(description="exact variable name in the kernel")
    meaning: str = Field(description="one line: what it holds (place, dataset, period or sync time of the file it was loaded from, unit) and why a follow-up could reuse it")


class Turn(BaseModel):
    answer: str                  = Field(description="the complete markdown answer, exactly as you would write it to the user; "
                                                     "quote with single quotes or apostrophes, never a double quote (it ends the field on some endpoints)")
    kept_variables: list[KeptVar] = Field(description="every variable you left in the kernel on purpose; temporaries are deleted")
    summary: str                 = Field(description="one line, at most 20 words: what was asked and what came out (place, dataset, period, quantity, files written). It is this turn's line in the index of earlier turns")


LIMITS = UsageLimits(**config.LIMITS)

LAST_CALL_COST_SHARE = 0.95   # the last-call note goes out once this share of cost_limit is spent
RETRY_TEXT_CAP = 2000         # characters kept of a rejected tool call and of the validation message it gets back
REASONING_SUMMARY = "concise" # the provider's summary of the model's reasoning, shown as the step line: None (off) |
                              # "auto" | "concise" | "detailed". OpenAI models on Bedrock since 2026-10-09 (Responses API).
                              # Mantle REJECTS the parameter for Gemma (400 unsupported_parameter reasoning.summary), so
                              # make_model sends None for google.* ids and Gemma's step line falls back to the tool names

HARNESS_NOTE = "Note from the harness:"   # starts the line files_exist appends when it cannot ask for a retry


def last_call_reason(usage, limits=LIMITS):
    """Why the next model call is the last one a limit allows, naming that limit; None while calls remain.
    Pydantic AI refuses a request once usage.requests == request_limit, refuses a tool call once usage.tool_calls ==
    tool_calls_limit, and checks cost_limit only after a response: hence limit - 1, limit, and a share of the cost."""
    if limits.request_limit is not None and usage.requests >= limits.request_limit - 1:
        call = min(usage.requests + 1, limits.request_limit)
        return f"this is model call {call} of the {limits.request_limit} allowed for this question"
    if limits.tool_calls_limit is not None and usage.tool_calls >= limits.tool_calls_limit:
        return f"all {limits.tool_calls_limit} tool calls allowed for this question are used"
    if limits.cost_limit is not None and usage.cost is not None and usage.cost >= LAST_CALL_COST_SHARE * limits.cost_limit:
        return f"${usage.cost:.4f} of the ${limits.cost_limit} allowed for this question is spent"
    return None


def make_model():
    """The model named in the config. This is the only place that knows the provider.
    bedrock-mantle: GPT-5.6 Luna on Bedrock Mantle (Responses API), bearer token minted now, lasts 12 hours.
    openai-compatible: any server speaking OpenAI chat completions at base_url (LM Studio, Ollama, vLLM).
    No reasoning effort, no prompt cache key, no cost (set limits.cost_limit to null); the model must support
    tool calling, since the tools and the final_result answer are tool calls."""
    if config.PROVIDER == "bedrock-mantle":
        # a Bedrock API key in AWS_BEARER_TOKEN_BEDROCK wins; without it a 12-hour key is minted from the AWS credentials
        api_key = os.getenv("AWS_BEARER_TOKEN_BEDROCK") or provide_token(region=config.REGION)
        provider = BedrockMantleProvider(base_url=config.BASE_URL, api_key=api_key)
        summary = REASONING_SUMMARY
        if config.MODEL_ID.startswith("google."):      # Gemma 4: Pydantic AI's Mantle provider only knows openai.* ids
            provider.model_profile = lambda model_id: {**openai_model_profile(model_id), "bedrock_mantle_interface": "openai-responses",
                                                       "openai_responses_tool_call_ids_are_response_scoped": True,
                                                       "openai_supports_strict_tool_definition": False}
            summary = None                             # Mantle rejects reasoning.summary for Gemma; None omits it from the request
        return BedrockMantleResponsesModel(
            config.MODEL_ID,
            provider=provider,
            settings=OpenAIResponsesModelSettings(max_tokens=config.MAX_TOKENS,
                                                  openai_reasoning_effort=config.REASONING_EFFORT,
                                                  openai_reasoning_summary=summary,
                                                  openai_prompt_cache_key=config.PROMPT_CACHE_KEY),
        )
    if config.PROVIDER == "openai-compatible":
        return OpenAIChatModel(
            config.MODEL_ID,
            provider=OpenAIProvider(base_url=config.BASE_URL, api_key=config.API_KEY),
            settings=ModelSettings(max_tokens=config.MAX_TOKENS),
        )
    raise ValueError(f"model.provider must be bedrock-mantle or openai-compatible, not {config.PROVIDER!r}")


def files_exist(ctx, turn: Turn) -> Turn:
    """Every /workspace/<file> the answer names must be on disk; otherwise the model gets the answer back.
    When no retry is possible, because the answer came on the last call a limit allows or the retries are used up,
    a retry would end the turn with no answer stored: the missing names are appended to the answer instead and the
    answer is accepted."""
    named = set(name.rstrip(".,;:") for name in re.findall(r"/workspace/([\w.\-]+)", turn.answer))
    missing = sorted(name for name in named if not (current.WORKSPACE / name).exists())
    if not missing:
        return turn
    no_retry_left = ctx.retry >= ctx.max_retries
    if no_retry_left or last_call_reason(ctx.usage, ctx.usage_limits or LIMITS):
        why = "the retry budget was used up" if no_retry_left else "the question ended at a usage limit"
        turn.answer += (f"\n\n{HARNESS_NOTE} these files named above do NOT exist in /workspace: "
                        f"{', '.join(missing)}. {why[0].upper() + why[1:]} before they were written.")
        return turn
    raise ModelRetry(f"the answer names files that do not exist in /workspace: {', '.join(missing)}. "
                     "Either create them now with run_python, or rewrite the answer without those paths. The check "
                     "matches the text /workspace/<name> wherever it appears, so writing the path again to say the "
                     "file was not written triggers this same check again. To say a file is missing, name it without "
                     "the /workspace/ prefix, or leave it out.")


def strip_tools_on_last_call(ctx, tool_defs):
    """On the last call a limit allows (last_call_reason) the model gets no function tools: only final_result is
    left, so it cannot run another tool and must answer. Insurance for the last-call note, which is advice only."""
    if last_call_reason(ctx.usage, ctx.usage_limits or LIMITS):
        return []
    return tool_defs


def cap_rejected_calls(messages):
    """A tool call whose arguments fail validation stays in the history twice: the call itself, and the validation
    message that echoes the whole invalid input back. A degenerate 85,000-character call then rides along in every later prompt, +32K tokens per step. Keep the first
    RETRY_TEXT_CAP characters of both; calls that were accepted are left whole."""
    rejected = {part.tool_call_id for message in messages if isinstance(message, ModelRequest)
                for part in message.parts if isinstance(part, RetryPromptPart) and part.tool_name}
    for message in messages:
        for part in message.parts:
            if isinstance(message, ModelRequest) and isinstance(part, RetryPromptPart) and part.tool_name:
                text = part.model_response()
            elif isinstance(message, ModelResponse) and isinstance(part, ToolCallPart) and part.tool_call_id in rejected:
                text = part.args_as_json_str()
            else:
                continue
            if len(text) > RETRY_TEXT_CAP:
                cut = text[:RETRY_TEXT_CAP] + f" ... [{len(text) - RETRY_TEXT_CAP} characters cut]"
                if isinstance(part, RetryPromptPart):
                    part.content = cut
                else:
                    part.args = cut
    return messages


def make_agent(model=None):
    """The agent. One agent serves every conversation: the tools read the current conversation
    when they run. instructions is a function, read when the first question runs (it needs a sandbox for the
    environment block), so the agent can be built before any conversation is loaded. model: for tests."""
    model = model or make_model()
    apply_custom_prices(model.system)        # config model.prices over the built-in price table
    agent = Agent(model, instructions=instructions, tools=TOOLS, output_type=Turn,
                  retries=config.RETRIES, tool_timeout=config.TOOL_TIMEOUT, capabilities=[ProcessHistory(cap_rejected_calls), PrepareTools(strip_tools_on_last_call)])
    agent.output_validator(files_exist)
    return agent
