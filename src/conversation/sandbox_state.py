import json
import subprocess
from datetime import datetime, timezone

import pandas as pd
import sandbox as sb

from .. import config
from . import current
from .store import all_turns, recent_turns

LAST_STOP_REASON = sb.STOP_REASON   # the one message for a stopped sandbox (restart note + terminal); never read from /workspace


def sandbox_id():
    """Short docker id of the running sandbox, "" if none. Changes on every start."""
    out = subprocess.run(["docker", "ps", "-q", "--filter", f"name=^{current.ID}$"],
                         capture_output=True, text=True)
    return out.stdout.strip()


def running_sandboxes():
    """Names of every running sandbox of this project, whatever conversation or terminal started it."""
    out = subprocess.run(["docker", "ps", "--filter", f"ancestor={sb.IMAGE}", "--format", "{{.Names}}"],
                         capture_output=True, text=True)
    return out.stdout.split()


def check_slot():
    """Refuse one more sandbox when max_running_containers are already up (in any terminal)."""
    up = running_sandboxes()
    if len(up) >= config.MAX_RUNNING_CONTAINERS:
        raise RuntimeError(f"{len(up)} sandbox(es) already running ({', '.join(up)}); the limit is "
                           f"{config.MAX_RUNNING_CONTAINERS} (max_running_containers in config.yaml). "
                           "Stop one with /stop in its terminal, or raise the limit.")


def start_sandbox_if_needed():
    """Start the sandbox when it is not running."""
    if sb.running(current.ID):
        return
    check_slot()
    sb.start(current.ID, **config.SANDBOX)


def sandbox_restarted():
    """True when the last stored turn ran on another sandbox than the one up now."""
    turns = all_turns()
    if not turns:
        return False                                   # first question: nothing to have lost
    return turns[-1]["sandbox"] != sandbox_id()


def variable_meanings():
    """{name: meaning} from kept_variables of the recent turns that ran on the sandbox up now; later turns win."""
    current_id = sandbox_id()
    meanings = {}
    for t in recent_turns():
        if t["sandbox"] != current_id:
            continue                                   # ran on an older sandbox: its variables are gone
        for v in json.loads(t["variables"]):
            meanings[v["name"]] = v["meaning"]
    return meanings


def time_and_data_lines():
    """The time now and when the two live files were last synced (cron replaces them while a conversation runs).
    These lines are in the state block and not in the system prompt because they change: the system prompt is
    the same text for every question, so it is read from the prompt cache."""
    now = datetime.now(timezone.utc)
    latest = pd.read_parquet(config.DATA_DIR / "latest.parquet", columns=["synced_at_utc"])
    forecast = pd.read_parquet(config.DATA_DIR / "forecast.parquet", columns=["model_run_date", "synced_at_utc"])
    lines = [f"time now: {now:%Y-%m-%d %H:%M} UTC ({now:%A})"]
    for name, table in [("latest.parquet", latest), ("forecast.parquet", forecast)]:
        synced = pd.Timestamp(table["synced_at_utc"].iloc[0])          # one sync time per file, the same in every row
        hours_ago = (now - synced).total_seconds() / 3600
        lines.append(f"{name} synced: {synced:%Y-%m-%d %H:%M} UTC ({hours_ago:.1f} h ago)")
    runs = forecast["model_run_date"].value_counts(normalize=True).sort_index()   # two dates for a few hours after a new run
    if len(runs) == 1:
        lines[-1] += f"; model run: {runs.index[0]}"
    else:
        lines[-1] += "; model runs: " + ", ".join(f"{date} ({share:.0%} of rows)" for date, share in runs.items())
    return lines


def state_block(restart_note=None):
    """The text put on top of every question: the time, the data sync times, what the sandbox holds right now."""
    state = sb.state(current.ID)
    meanings = variable_meanings()
    lines = ["### sandbox state now"] + time_and_data_lines()

    if restart_note:
        lines.append(f"kernel: {restart_note}")

    if state["vars"]:
        lines.append("variables (name: type — what it holds):")
        for name, vtype in state["vars"].items():
            lines.append(f"  {name}: {vtype} — {meanings.get(name, 'not described')}")
    else:
        lines.append("variables: none")

    lines.append(f"memory used: {state['rss_mb']} of {state['memory_limit_mb']} MB; "
                 f"storage used: {state['workspace_mb']} of {state['workspace_cap_mb']} MB in /workspace")
    return "\n".join(lines)


RELEASE_MEMORY = """%reset -f out
__import__('gc').collect()
__import__('pyarrow').default_memory_pool().release_unused()
__import__('ctypes').CDLL('libc.so.6').malloc_trim(0)"""


def cleanup_kernel():
    """After a finished turn: keep the variables recent turns named in kept_variables, delete the rest."""
    keep = variable_meanings()
    live = sb.state(current.ID)["vars"]
    kept    = [name for name in live if name in keep]
    deleted = [name for name in live if name not in keep]
    # del + gc alone give nothing back to the OS (measured 2026-09-30: 636 MB before and after). Three more steps
    # bring a turn back to ~280 MB: IPython's Out cache holds every value a cell returned as its last expression,
    # pyarrow's pool keeps freed buffers for reuse, and libc keeps its arenas. __import__(...) instead of import,
    # so no new variable appears in the kernel.
    code = ("del " + ", ".join(deleted) + "\n" if deleted else "") + RELEASE_MEMORY
    sb.exec_code(current.ID, code)
    return kept, deleted
