import hashlib, http.client, json, os, socket, subprocess, threading, time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR     = PROJECT_ROOT / "DATA"                  # latest.parquet, forecast.parquet, MERRA2_ARCHIVE/ (gitignored)
CONV_DIR     = PROJECT_ROOT / "conversation_data"     # one sub-folder per conversation (gitignored)
IMAGE        = "vayu-sandbox"
STOP_REASON  = ("stopped by one of: the memory limit, the /workspace storage cap (newest files deleted to get "
                "back under it), the idle timeout, or the user")  # the one message for a gone container. The host never reads
                                                                  # a file from /workspace: the container could make it a symlink


def _folder_bytes(folder):
    total = 0
    for root, _, names in os.walk(folder):
        for n in names:
            total += os.lstat(os.path.join(root, n)).st_size    # lstat: a symlink counts as itself, never as its target
    return total


def _alive(container_id):
    out = subprocess.run(["docker", "ps", "-q", "--no-trunc", "--filter", f"id={container_id}"], capture_output=True, text=True)
    return out.stdout.strip() != ""


def _host_storage_guard(conv_id, container_id, cap):
    """Backstop for the storage watchdog inside exec_server.py. That one runs in the same process as the model's
    code, which could in principle switch it off; this one runs in the terminal's own process, outside the
    container, once a second, for as long as the container it was started for is up."""
    ws = CONV_DIR / conv_id
    tick = 0
    while True:
        time.sleep(1)
        tick += 1
        if tick % 10 == 0 and not _alive(container_id):                 # idle stop, OOM, stop(): nothing left to guard
            return
        used = _folder_bytes(ws)
        if used <= cap:
            continue
        stop(conv_id)                                                    # docker rm -f: immediate, nothing inside can block it
        used = _folder_bytes(ws)                                         # measure again now that nothing else writes or deletes
        for p in sorted((p for p in ws.rglob("*") if p.is_file() and not p.is_symlink() and p != ws / "exec.sock"),
                        key=lambda p: p.lstat().st_mtime, reverse=True):  # newest first, like exec_server
            if used <= cap:
                break
            used -= p.lstat().st_size
            p.unlink()
        return                                                           # no note written: the host never touches a file in /workspace
                                                                         # (the container could make it a symlink to a file of this machine)


BUILD_INPUTS = ["Dockerfile", "exec_server.py", "download_natural_earth.py"]   # what the image is made of


def build_hash():
    """One hash over the files the image is built from: changes when any of them changes."""
    h = hashlib.sha256()
    for name in BUILD_INPUTS:
        h.update((Path(__file__).parent / name).read_bytes())
    return h.hexdigest()[:16]


def ensure_image():
    """Build the image when it is missing or was built from other files (the hash is a label on the image).
    After an edit or a git pull that touched sandbox/, the next start rebuilds; nothing to remember."""
    out = subprocess.run(["docker", "image", "inspect", IMAGE, "--format", '{{index .Config.Labels "vayu.build_hash"}}'],
                         capture_output=True, text=True)
    current_hash = build_hash()
    if out.returncode == 0 and out.stdout.strip() == current_hash:
        return
    why = "first run" if out.returncode != 0 else "sandbox/ changed since the image was built"
    print(f"building the {IMAGE} image ({why}, a few minutes) ...")
    subprocess.run(["docker", "build", "-t", IMAGE, "--label", f"vayu.build_hash={current_hash}",
                    str(Path(__file__).parent)], check=True)


def start(conv_id, memory="3g", cpus=2, workspace_gb=1, idle_minutes=60):
    """docker run with every limit; returns /env once the server answers."""
    ws = CONV_DIR / conv_id
    ws.mkdir(parents=True, exist_ok=True)
    stop(conv_id)                                                    # never two containers for one conversation
    ensure_image()
    cmd =["docker", "run", "-d", "--rm", "--name", conv_id,
        "--network", "none",                                         # no internet, no LAN
        "--memory", memory, "--memory-swap", memory,                 # RAM cap, no swap
        "--cpus", str(cpus),
        "--pids-limit", "256",                                       # no fork bombs
        "--read-only", "--tmpfs", "/tmp:size=256m",                  # image files can't be changed; /tmp is small
        "--ulimit", f"fsize={int(workspace_gb * 1e9)}",              # no single file above N GB (kernel enforced)
        "--cap-drop", "ALL",                                         # no privileges at all
        "--security-opt", "no-new-privileges",                       # and no way to gain any (setuid programs)
        "--user", f"{os.getuid()}:{os.getgid()}",                    # files it writes are yours, not root's
        "-e", f"WORKSPACE_GB={workspace_gb}", "-e", f"IDLE_MINUTES={idle_minutes}",
        "-v", f"{DATA_DIR}:/data:ro",                                # the data folder, read-only. The folder, not the files:
                                                                     # cron replaces latest/forecast, a file mount would keep the old one
        "-v", f"{ws}:/workspace",                                    # the only writable place (+ the socket)
        IMAGE]
    container_id = subprocess.run(cmd, check=True, capture_output=True, text=True).stdout.strip()
    threading.Thread(target=_host_storage_guard, args=(conv_id, container_id, int(workspace_gb * 1e9)), daemon=True).start()
    for _ in range(100):                                             # wait until the server answers
        try:
            return env(conv_id)
        except OSError:
            time.sleep(0.2)
    # did not come up (and --rm already removed it): run it once more in the foreground to see why
    try:
        r = subprocess.run([x for x in cmd if x not in ("-d", "--rm")], capture_output=True, text=True, timeout=10)
        raise RuntimeError(f"sandbox '{conv_id}' did not start:\n{r.stdout}{r.stderr}")
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"sandbox '{conv_id}' starts but did not answer within 20 s")
    finally:
        stop(conv_id)


def stop(conv_id):
    subprocess.run(["docker", "rm", "-f", conv_id], capture_output=True)


def running(conv_id):
    out = subprocess.run(["docker", "ps", "-q", "--filter", f"name=^{conv_id}$"], capture_output=True, text=True)
    return out.stdout.strip() != ""


class UnixHTTP(http.client.HTTPConnection):                          # HTTP over the socket file in the workspace
    def __init__(self, path, timeout):
        super().__init__("localhost", timeout=timeout)
        self.path = path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.path)


def call(conv_id, endpoint, payload=None, timeout=30):
    conn = UnixHTTP(str(CONV_DIR / conv_id / "exec.sock"), timeout)
    if payload is None:                                              # GET: no body, the server never reads one
        conn.request("GET", endpoint)
    else:
        conn.request("POST", endpoint, body=json.dumps(payload), headers={"Content-Type": "application/json"})
    out = json.loads(conn.getresponse().read())
    conn.close()
    return out


# ── the 4 endpoints ──────────────────────────────────────────────────────────
def env(conv_id):   return call(conv_id, "/env")
def state(conv_id): return call(conv_id, "/state")
def reset(conv_id): return call(conv_id, "/reset", {})


def exec_code(conv_id, code, timeout=60):
    """Run one cell. Never raises: a dead container comes back as ok=False with an explanation."""
    try:
        return call(conv_id, "/exec", {"code": code, "timeout": timeout}, timeout=timeout + 10)
    except OSError as e:                                             # socket refused / reset / timed out
        if running(conv_id):                                         # the server dropped this one request (a crash in the
            return {"ok": False,                                     # handler, or the socket timed out); the kernel is alive
                    "error": f"the sandbox did not answer this call ({type(e).__name__}): the cell may not have run "
                             f"to the end. Variables and files are kept (the next result lists what changed). Run the cell again, "
                             f"simpler, or with a longer timeout."}
        return {"ok": False, "error": f"sandbox '{conv_id}' is not running: {STOP_REASON}. "   # the container is gone
                                      f"All variables are lost, files are kept. start('{conv_id}') gives a fresh sandbox."}
