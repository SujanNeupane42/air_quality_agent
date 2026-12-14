import json
import re
from datetime import datetime, timezone

from rich.markup import escape

from pydantic_ai import Agent, UsageLimitExceeded
from pydantic_ai.messages import (ModelMessagesTypeAdapter, UserPromptPart, TextPart, ThinkingPart, ToolCallPart,
                                  ToolReturnPart, RetryPromptPart)

from .. import config
from ..conversation.store import save_turn, token_columns, conversation_cost, recent_turns
from ..conversation.sandbox_state import sandbox_id, cleanup_kernel
from ..conversation.context import build_context, tool_text, turn_summary
from .build import LIMITS, last_call_reason, HARNESS_NOTE, RETRY_TEXT_CAP
from ..terminal.view import console          # the terminal's console: its spinner and these lines share it


def show_part(p, with_tools=False):
    if isinstance(p, UserPromptPart):
        print(f"  >>> USER        : {p.content}")
    elif isinstance(p, ThinkingPart):
        print(f"  ... THINKING    : {p.content or '<no text>'}")
    elif isinstance(p, TextPart):
        print(f"  <<< {'TEXT    ' if with_tools else 'ANSWER  '}    : {p.content}")
    elif isinstance(p, ToolCallPart):
        print(f"  --> TOOL CALL   : {p.tool_name}({p.args})")
    elif isinstance(p, ToolReturnPart):
        print(f"  <-- TOOL RESULT : {p.tool_name} -> {tool_text(p)}")
    elif isinstance(p, RetryPromptPart):
        print(f"  !!! RETRY       : {p.tool_name}: {p.content}")


def usage_line(u):
    """Tokens and cost of one model call (RequestUsage) or of a whole turn (RunUsage)."""
    uncached  = u.input_tokens - u.cache_read_tokens - u.cache_write_tokens
    reasoning = u.details.get("reasoning_tokens", "n/a")
    cost      = f"${u.cost:.4f}" if u.cost is not None else "cost n/a"
    return (f"in {u.input_tokens} (uncached {uncached}, cache read {u.cache_read_tokens}, "
            f"cache write {u.cache_write_tokens}) | out {u.output_tokens} (reasoning {reasoning}) | {cost}")


def step_line(response):
    """One line for the step: the provider's reasoning summaries (REASONING_SUMMARY in build.py; one or more per
    step, joined), else any text the model wrote with its tool calls, else the tool names. Nothing is asked of the
    model for this line: a model whose endpoint sends no summary (Gemma) shows the tool names."""
    summaries = [one_line(p.content) for p in response.parts if isinstance(p, ThinkingPart) and p.content.strip()]
    text = one_line(" ".join(p.content for p in response.parts if isinstance(p, TextPart)))
    tools = [p.tool_name for p in response.parts if isinstance(p, ToolCallPart)]
    line = " ".join(summaries) if summaries else text
    if line:
        return f"{line} ({', '.join(tools)})" if tools else line
    return "final answer" if tools == ["final_result"] else ", ".join(tools)


def one_line(text):
    """A summary as one line: its **bold headings** become "Heading:", line breaks and runs of spaces one space."""
    text = re.sub(r"\*\*(.+?)\*\*:?\s*", r"\1: ", text)
    return re.sub(r"\s+", " ", text).strip()



def last_call_note(usage, limits):
    """The note for the model when the next request is the last one a limit allows, naming that limit; None otherwise."""
    reason = last_call_reason(usage, limits)
    if reason is None:
        return None
    return (f"LAST CALL: {reason}. run_python, geocode and every other tool are removed from this call: only "
            "final_result is available. Call final_result now with what you have: the values already verified, the files already "
            "written under their names, and a plain statement of what was not done and why. Nothing is left out: "
            "when a requested value or file is missing, say which one and that the limit was reached.")


async def print_steps(run, show, limits=LIMITS):
    """Walk the agent loop node by node. show["tool_calls"]: everything that goes to and comes from the model.
    Otherwise show["steps"]: one line per step (step_line); show["step_tokens"]: its tokens and cost.
    limits: the UsageLimits of this run, for the last-call note. Returns that note's reason, or None."""
    step = 0
    so_far = 0     # cost of this question up to and including the current step
    forced = None  # the limit reason of the last-call note, once one was sent
    async for node in run:
        if Agent.is_model_request_node(node):
            step += 1
            note = last_call_note(run.usage, limits)
            if note:
                node.request.parts.append(UserPromptPart(note))
                forced = forced or note.split(":", 1)[1].split(".", 1)[0].strip()
                if show.get("steps") or show.get("tool_calls"):
                    print(f"  last call -> {forced}")
            if show.get("tool_calls"):
                print(f"\n--- step {step}: to model")
                for p in node.request.parts:
                    show_part(p)
            elif show.get("steps"):
                for p in node.request.parts:
                    if isinstance(p, RetryPromptPart):
                        print(f"  retry -> {p.tool_name}: {str(p.content)[:RETRY_TEXT_CAP]}")
        elif Agent.is_call_tools_node(node):
            response = node.model_response
            so_far += response.usage.cost or 0
            so_far_text = f" | so far ${so_far:.4f}"
            if show.get("tool_calls"):
                print(f"--- step {step}: from model")
                for p in response.parts:
                    show_part(p, with_tools=bool(response.tool_calls))
                print(f"      {usage_line(response.usage)}{so_far_text}")
            else:
                if show.get("steps"):
                    console.rule(style="dim")
                    console.print(f"[bold cyan]step {step}:[/] {escape(step_line(response))}", highlight=False)
                if show.get("step_tokens"):
                    console.print(f"        {usage_line(response.usage)}{so_far_text}", style="dim", highlight=False)
    return forced


def drop_images(messages):
    """Remove every image from the turn's messages (the label line before each one stays). The files are on disk."""
    for message in messages:
        for part in message.parts:
            if isinstance(part, ToolReturnPart) and isinstance(part.content, list):
                part.content = [item for item in part.content if isinstance(item, str)]


async def ask(agent, question, limits=LIMITS, show=None):
    """One question. Returns the stored row as a dict (with "turn"), or None when the conversation budget is used up.
    show: the terminal.verbose flags (default: the config's)."""
    if show is None:
        show = config.VERBOSE
    # 1 · budget
    spent = conversation_cost()
    if config.CONV_COST_LIMIT is not None and spent >= config.CONV_COST_LIMIT:
        print(f"=== conversation budget used: ${spent:.4f} of ${config.CONV_COST_LIMIT}. Start a new conversation.")
        return None

    # 2 · build the context: history from SQLite + state block from the sandbox (section 3)
    history, prompt, restart_note = build_context(question)
    if show.get("tool_calls"):
        print(f"=== {question}\n    ({len(recent_turns())} earlier turns in context; conversation so far ${spent:.4f})")

    # 3 · run
    status = "ok"
    async with agent.iter(prompt, message_history=history, usage_limits=limits) as run:
        try:
            forced = await print_steps(run, show, limits)
            if forced:
                status = "forced"
                print(f"\n=== FORCED final answer: {forced}")
        except UsageLimitExceeded as e:
            status = "stopped"
            print(f"\n=== STOPPED: {e}\n    (cost counted; the model will not see this turn)")

    # 4 · store
    messages = run.new_messages()
    drop_images(messages)                    # image bytes are not stored; the PNGs are in the workspace folder
    row = {
        "asked":        datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "status":       status,
        "question":     question,
        "answer":       None,
        "summary":      turn_summary(messages),
        "model_summary": None,
        "variables":    None,
        "sandbox":      sandbox_id(),        # read now: run_python may have restarted it during the turn
        "restart_note": restart_note,
        "requests":     run.usage.requests,
        "tool_calls":   run.usage.tool_calls,
        **token_columns(run.usage),
        "messages":     ModelMessagesTypeAdapter.dump_json(messages).decode(),
    }
    if status in ("ok", "forced"):
        out = run.result.output
        if HARNESS_NOTE in out.answer:       # files_exist corrected the answer itself: no retry was possible
            status = row["status"] = "forced"
        row["answer"] = out.answer
        row["model_summary"] = out.summary[:300] # clipping the summary in case model does not follow instruction of generating a lighjt summary
        row["variables"] = json.dumps([v.model_dump() for v in out.kept_variables])
    row["turn"] = save_turn(row)

    # 5 · kernel cleanup (only after a finished turn)
    if status in ("ok", "forced"):
        kept, deleted = cleanup_kernel()
        if show.get("tool_calls"):
            print(f"\n=== KERNEL: kept {', '.join(kept) or 'nothing'} | deleted {', '.join(deleted) or 'nothing'}")
    return row
