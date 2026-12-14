from PIL import Image as PILImage
from pydantic_ai.messages import BinaryImage
import sandbox as sb

from .. import config
from ..conversation import current
from ..conversation.sandbox_state import start_sandbox_if_needed


def workspace_file(name):
    """The real place of a file the sandbox named, or None when it is not a file inside this conversation's
    /workspace: a name with ".." in it, or a symlink pointing out of the folder. The container writes /workspace,
    so nothing in it is trusted."""
    path = (current.WORKSPACE / name).resolve()                       # follows ".." and symlinks
    if path.is_relative_to(current.WORKSPACE.resolve()) and path.is_file():
        return path
    return None


def image_for_model(name):
    """One PNG from /workspace as the model receives it: a label line, then the image itself."""
    path = workspace_file(name)
    if path is None:
        return [f"[image: {name}: not a file in /workspace, not shown]"]
    width, height = PILImage.open(path).size
    tokens = int(190 + 0.94 * width * height / 1000)      # fitted on Luna 2026-09-30; the API does not report image tokens
    label = f"[image: {name}, {width}x{height} px, ≈{tokens} tokens]"
    return [label, BinaryImage.from_path(path)]


def run_python(code: str, timeout: int = 60) -> str | list:
    '''Run Python code in this conversation's sandbox (a persistent IPython kernel) and return what happened.
    Pre-imported: numpy as np, pandas as pd, matplotlib.pyplot as plt, seaborn as sns, duckdb.
    Pre-defined: LATEST and FORECAST (paths of two small parquet files), HISTORY (the glob over 26 yearly parquet
    files, 579 million rows), and the DuckDB views latest, forecast and history over the same three.
    The data is read-only. The system where the code executes is very lightweight.
    Variables persist between calls. No network. Memory, CPU and storage limits: see "sandbox environment".
    What comes back, like a notebook cell:
    - stdout: everything you print(); stderr: warnings.
    - result: the value of the last expression if it is not an assignment (a DataFrame comes back as shape, dtypes,
      head and tail). Assign to a variable to suppress it.
    - stdout, stderr and result are each cut to 4000 characters (middle removed, marked "[N chars clipped]").
      Show only what you need: a small slice, .to_string() on a few rows, or aggregate first. Never print a whole
      table; save it as CSV under /workspace/ and report the file name.
    - Figures: save them yourself with fig.savefig('/workspace/<descriptive_name>.png'); a figure left unsaved is
      closed and lost. No plt.show(). All PNG names written by the cell are returned under figures,
      and the images themselves are shown to you right after (the first 4 per call): look at them for double checking or verification.
    - new/changed variables with type and shape, files written, elapsed time and memory used of the limit.
    Write any export (parquet, csv, png) under /workspace/.
    Limits: no network and no files outside /data (read-only) and /workspace; memory, CPU and storage caps as in
    the "sandbox environment" block of the system prompt, and a cell that exceeds them or the timeout is killed:
    the variables of a killed kernel are gone (files stay); a failed cell leaves nothing behind and is re-run from
    scratch; nothing is shown beyond 4000 characters per field and 4 images per call; a DuckDB relation that is
    not run (.df()) comes back as "a query that has not run yet", not as a table.

    Args:
        code: the Python code of one cell, as in a notebook: one step (load, aggregate, test, check or plot), at
            most about 20 lines, ending with the object to show or a print of it.
        timeout: seconds the cell may run before it is killed (default 60, at most 110: the tool call itself is cut
            off at 120 s, so a longer step is split into cells, never given a bigger timeout).
    '''
    start_sandbox_if_needed()
    r = sb.exec_code(current.ID, code, timeout)
    out = []
    if r.get("stdout"):       out.append("stdout:\n" + r["stdout"].rstrip())
    if r.get("stderr"):       out.append("stderr:\n" + r["stderr"].rstrip())
    if r.get("error"):        out.append("ERROR: " + r["error"])
    if r.get("result"):       out.append("result:\n" + r["result"])
    if r.get("figures"):      out.append("figures saved: " + ", ".join(r["figures"]))
    if r.get("new_files"):    out.append("files written: " + ", ".join(r["new_files"]))
    if r.get("vars_new"):     out.append(f"new variables: {r['vars_new']}")
    if r.get("vars_changed"): out.append(f"changed variables: {r['vars_changed']}")
    if "elapsed_s" in r:      out.append(f"[{r['elapsed_s']} s | memory used {r['rss_mb']} of {r.get('memory_limit_mb')} MB]")
    text = "\n".join(out) or "(no output)"

    figures = r.get("figures") or []
    if not figures:
        return text

    # the text, then the images the cell saved (at most MAX_IMAGES_PER_CALL): the model sees them in this result
    content = [text]
    for name in figures[:config.MAX_IMAGES_PER_CALL]:
        content += image_for_model(name)
    not_shown = figures[config.MAX_IMAGES_PER_CALL:]
    if not_shown:
        content.append(f"[{len(not_shown)} more figures saved but not shown: {', '.join(not_shown)}; view_figure(name) shows one]")
    return content


def view_figure(name: str) -> str | list:
    '''Look at one PNG from /workspace, e.g. a figure made in an earlier question (earlier answers name their files).
    Do NOT use it for figures made in this question: every run_python result already shows you the PNGs it saved,
    and once you have seen an image it stays in front of you. Use it only when the question depends on what an
    older figure shows and the earlier answer does not already say it. An image costs tokens on every later call
    of the question (its label line gives the estimate).
    Limits: PNG files of this conversation's /workspace only (no CSV, no other conversation); a file the storage
    guard deleted is gone; it shows the image, it does not read numbers off it for you.

    Args:
        name: the PNG's file name in /workspace as an earlier answer gave it ("delhi_annual_pm25.png"; a
            "/workspace/" or "sandbox:" prefix is accepted).
    '''
    name = name.replace("sandbox:", "").replace("/workspace/", "")    # accept the full path too
    if not name.lower().endswith(".png"):
        return f"{name}: only PNG files can be viewed"
    if workspace_file(name) is None:
        return f"{name}: no such file in /workspace (check the name in the earlier answer). The file could also have been deleted! or maybe check the spelling of the name."
    return image_for_model(name)
