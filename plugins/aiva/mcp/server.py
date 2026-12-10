#!/usr/bin/env python3
"""MCP server of the aiva plugin. The Claude desktop app starts it on the user's computer, so the
scripts it runs reach the system key store, which the app's Linux VM cannot.

It knows nothing about the AIVA API. Tools:
- profiles, profile_add, profile_use, profile_remove, profile_check: thin wrappers over auth.py;
  a key is typed only into a hidden dialog that auth.py opens (macOS; elsewhere a terminal), and no answer carries a key.
- run: runs account_api.py, tenant_api.py or home.py of this plugin on the Mac with the given
  arguments, in ~/.aiva, and returns their output. No shell; no other script. An image that
  `home.py docs images <page> <n>` loaded into ~/.aiva/cache comes back as an image.
Standard library only; MCP over stdio, one JSON-RPC message per line.
"""
import base64, io, json, os, re, shutil, subprocess, sys
from contextlib import redirect_stdout
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent / "skills" / "aiva-api"
PLUGIN_JSON = Path(__file__).resolve().parent.parent / ".claude-plugin" / "plugin.json"
os.environ["AIVA_MCP"] = "1"
sys.path.insert(0, str(SKILL))
import auth  # noqa: E402

VERSION = "0.0.5"
os.environ.setdefault("AIVA_CHAT_PLUGIN", VERSION)
os.environ["AIVA_SERVER_PID"] = str(os.getpid())
SCRIPTS = ("account_api.py", "tenant_api.py", "home.py")
STDOUT_LIMIT = 60000
RUN_TIMEOUT = 600
NAME = {"type": "string", "description": "profile name"}
TOOLS = [
    {"name": "profiles", "description": "List AIVA profiles: name, key level (account, partner, tenant), owner email, target account, key storage, base URL; the selected one is marked with *. Never a key.",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "profile_add", "description": "Add or replace a profile. A hidden dialog asks the user for the API key (macOS; on another system the answer names the terminal command); the key never passes through the chat and is stored in the system key store. Then one read request checks it.",
     "inputSchema": {"type": "object", "properties": {"profile": NAME,
                                                      "base": {"type": "string", "description": "API base URL; default https://api.aiva.apifonica.com"},
                                                      "account_sid": {"type": "string", "description": "acc_… for a tenant-level key that acts inside one account"}},
                     "required": ["profile"]}},
    {"name": "profile_use", "description": "Select the profile every request uses.",
     "inputSchema": {"type": "object", "properties": {"profile": NAME}, "required": ["profile"]}},
    {"name": "profile_target", "description": "Set the account a tenant or partner key acts in (sent as X-Account-Sid), or clear it. Without account_sid, the user picks one from a macOS list of the key's accounts.",
     "inputSchema": {"type": "object", "properties": {"account_sid": {"type": "string", "description": "acc_…"},
                                                      "clear": {"type": "boolean"}}}},
    {"name": "profile_mark", "description": "Record whether the selected profile works in a test account (objects a guide creates need no question there) or a live one. Ask the user first.",
     "inputSchema": {"type": "object", "properties": {"test": {"type": "boolean"}}, "required": ["test"]}},
    {"name": "profile_remove", "description": "Delete a profile and its stored key, after the user confirms in a macOS dialog.",
     "inputSchema": {"type": "object", "properties": {"profile": NAME}, "required": ["profile"]}},
    {"name": "profile_check", "description": "One read request with the key of a profile (default: the selected one).",
     "inputSchema": {"type": "object", "properties": {"profile": NAME}}},
    {"name": "run_read", "description": "Read only. Run account_api.py, tenant_api.py or home.py of the aiva skill on this computer, exactly as on the command line; the client refuses any API request other than GET or an operation the specification marks x-stores-nothing (a validation, for example), and home.py write and lessons add. Use it for every read, show, schema, check, docs and guide call. Returns exit code, stdout and stderr. Starts in ~/.aiva, so file paths are relative to ~/.aiva (for example --body work/scenario/new-demo/scenario.json). Every API answer is saved whole in a file under ~/.aiva/work and stderr names it; an answer that is not JSON (audio, CSV) is saved byte for byte as its own file (stderr: 'body file: …'), to be opened with open_file; a long answer prints a summary; read parts with home.py json <file> <path>. stdout is cut after 60000 characters. With no profile selected, the user is asked in a macOS dialog. home.py docs reads the docs portal by page, section and operation; home.py docs images <page> <n> returns the image itself. home.py guide <name> prints a guide of the skill (map, scenario, agent, diagnose, sms, results, tenant), downloaded from the docs portal and cached.",
     "inputSchema": {"type": "object", "properties": {
         "script": {"type": "string", "enum": list(SCRIPTS)},
         "args": {"type": "array", "items": {"type": "string"}, "description": 'for example ["call", "GetScenario", "-p", "id=scn_…"]'},
         "stdin": {"type": "string", "description": "text for the script's stdin, for --body -"}},
         "required": ["script", "args"]}},
    {"name": "run_write", "description": "Changes data. The same as run_read, and it also sends POST, PUT, PATCH and DELETE requests and writes files with home.py write and lessons add. Use it only for a change the user agreed to. Returns exit code, stdout and stderr. Starts in ~/.aiva, so file paths are relative to ~/.aiva (for example --body work/scenario/new-demo/scenario.json). Every API answer is saved whole in a file under ~/.aiva/work and stderr names it; an answer that is not JSON (audio, CSV) is saved byte for byte as its own file (stderr: 'body file: …'), to be opened with open_file; a long answer prints a summary; read parts with home.py json <file> <path>. stdout is cut after 60000 characters. With no profile selected, the user is asked in a macOS dialog. home.py docs reads the docs portal by page, section and operation; home.py docs images <page> <n> returns the image itself. home.py guide <name> prints a guide of the skill (map, scenario, agent, diagnose, sms, results, tenant), downloaded from the docs portal and cached.",
     "inputSchema": {"type": "object", "properties": {
         "script": {"type": "string", "enum": list(SCRIPTS)},
         "args": {"type": "array", "items": {"type": "string"}, "description": 'for example ["call", "GetScenario", "-p", "id=scn_…"]'},
         "stdin": {"type": "string", "description": "text for the script's stdin, for --body -"}},
         "required": ["script", "args"]}},
    {"name": "open_file", "description": "Open a file that the client saved under ~/.aiva/work with its default app (macOS, Windows, Linux): an audio answer plays, a CSV export opens. The client saves every answer that is not JSON (audio, CSV) as a file and names it on stderr as 'body file: work/...'. With reveal, show the file in the file manager instead. The file does not reach the chat: for that the user adds the folder ~/.aiva/work/tts to the chat. Only files under ~/.aiva/work.",
     "inputSchema": {"type": "object", "properties": {
         "path": {"type": "string", "description": "the path stderr named, relative to ~/.aiva (work/tts/003-AdapterTtsPostEngine.mp3) or absolute"},
         "reveal": {"type": "boolean", "description": "show the file in the file manager instead of opening it"}},
         "required": ["path"]}},
]


class Fail(Exception):
    pass


def osa(script):
    r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True)
    return r.returncode, r.stdout.strip()


def tool_hints(text):
    """auth.py names its terminal commands; through MCP the same actions are tools."""
    text = re.sub(r"(?:run\s+)?(?:python3 )?auth\.py add (\S+)(?: --insecure-file)?",
                  lambda m: "call the profile_add tool" + ("" if m[1] == "<profile>" else f" (profile {m[1]})"), text)
    return re.sub(r"(?:run\s+)?(?:python3 )?auth\.py target <acc_\.\.\.>", "call the profile_target tool", text)


def call_auth(fn, **kw):
    """Run an auth.py command; its prints are the answer, its sys.exit text is the error."""
    out = io.StringIO()
    try:
        with redirect_stdout(out):
            fn(type("A", (), kw)())
    except SystemExit as e:
        raise Fail(tool_hints((out.getvalue() + str(e.code or "")).strip()))
    return tool_hints(out.getvalue().strip())


def add(profile, base=None, account_sid=None):
    keyring_ready()
    return call_auth(auth.cmd_add, profile=profile, insecure_file=False,
                     base=base or auth.DEFAULT_BASE, account_sid=account_sid)


def ensure_profile():
    """A selected profile; a dialog when there is none, or several and none is selected."""
    cfg = auth.load()
    if os.environ.get("AIVA_PROFILE") or cfg.get("profile") in cfg["profiles"]:
        return
    names = list(cfg["profiles"])
    if not names:
        code, name = osa('text returned of (display dialog "No AIVA profile yet. Name the profile for your API key:" '
                         'default answer "main" with title "AIVA" buttons {"Cancel", "Next"} default button "Next")')
        if code != 0 or not name:
            raise Fail("the user cancelled: no profile added")
        add(name)
        return
    items = ", ".join(json.dumps(n) for n in names)
    code, name = osa(f'choose from list {{{items}}} with title "AIVA" with prompt "Which AIVA profile should Claude use?"')
    if code != 0 or name in ("", "false"):
        raise Fail("the user cancelled: no profile selected")
    call_auth(auth.cmd_default, profile=name)


PACKAGES = ("keyring", "pyyaml", "jsonschema")
IMPORTS = "import keyring, yaml, jsonschema"
PIP_TIMEOUT = 180
_python = {}


def python():
    """The Python that runs the scripts, found once per process. On the first run it creates
    ~/.aiva/venv and installs PACKAGES. When that fails, a system python that already has the
    packages is used; otherwise every call gets the same error and pip does not run again."""
    if "exe" in _python:
        return _python["exe"]
    if "error" in _python:
        raise Fail(_python["error"])
    venv = Path.home() / ".aiva" / "venv"
    exe = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if exe.exists() and subprocess.run([str(exe), "-c", IMPORTS], capture_output=True).returncode == 0:
        _python["exe"] = str(exe)
        return str(exe)
    try:
        if not exe.exists():
            subprocess.run([sys.executable, "-m", "venv", str(venv)], check=True, capture_output=True, timeout=PIP_TIMEOUT)
        subprocess.run([str(exe), "-m", "pip", "install", "--quiet", *PACKAGES], check=True, capture_output=True,
                       timeout=PIP_TIMEOUT)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError) as e:
        if subprocess.run([sys.executable, "-c", IMPORTS], capture_output=True).returncode == 0:
            _python["exe"] = sys.executable
            return sys.executable
        err = getattr(e, "stderr", b"") or b""
        _python["error"] = (f"could not set up {venv}: {err.decode(errors='replace')[-2000:] or e}. Run in a terminal, "
                            f"then restart the app: {sys.executable} -m venv {venv} && {exe} -m pip install {' '.join(PACKAGES)}")
        raise Fail(_python["error"])
    _python["exe"] = str(exe)
    return str(exe)


def keyring_ready():
    """auth.py imports keyring in this process for profile_add and profile_remove. Outside macOS it
    has no fallback, so the packages of the venv are put on sys.path first."""
    if sys.platform == "darwin":
        return
    exe = python()
    if exe == sys.executable:
        return
    r = subprocess.run([exe, "-c", "import sysconfig; print(sysconfig.get_paths()['purelib'])"],
                       capture_output=True, text=True)
    if r.returncode == 0 and r.stdout.strip() not in sys.path:
        sys.path.append(r.stdout.strip())


def run(script, args, stdin=None, read_only=True):
    if script not in SCRIPTS:
        raise Fail(f"run takes only {', '.join(SCRIPTS)}")
    if not isinstance(args, list) or not all(isinstance(a, str) for a in args):
        raise Fail("args is a list of strings")
    if "--profile" not in args and script != "home.py":
        ensure_profile()
    home = Path.home() / ".aiva"
    home.mkdir(exist_ok=True)
    def once():
        try:
            env = {k: v for k, v in os.environ.items() if k != "AIVA_READ_ONLY"}
            env["AIVA_MCP"] = "1"
            if read_only:
                env["AIVA_READ_ONLY"] = "1"
            return subprocess.run([python(), str(SKILL / script), *args], cwd=home, input=stdin, env=env,
                                  capture_output=True, text=True, timeout=RUN_TIMEOUT)
        except subprocess.TimeoutExpired:
            raise Fail(f"{script} did not finish in {RUN_TIMEOUT} s")

    r = once()
    if "needs a target account" in r.stderr and "--account-sid" not in args:
        choose_account()
        r = once()
    out = r.stdout
    if len(out) > STDOUT_LIMIT:
        out = (out[:STDOUT_LIMIT] + f"\n… cut: {STDOUT_LIMIT} of {len(r.stdout)} characters shown. Ask again with "
               "--fields a,b,… (only those fields of each row), or read the saved answer file (stderr names it) "
               "in parts with home.py json <file> <path>.")
    result = {"exit_code": r.returncode, "stdout": out, "stderr": tool_hints(r.stderr[-8000:])}
    cache = (home / "cache").resolve()
    images = [Path(m) for m in re.findall(r"(?m)^image-file: (.+)$", r.stdout)]
    images = [f for f in images if f.resolve().is_file() and cache in f.resolve().parents]
    if images:
        result["_images"] = images[:3]
    return result


def open_file(path, reveal=False):
    if not isinstance(path, str) or not path:
        raise Fail("path is the file stderr named, for example work/tts/003-AdapterTtsPostEngine.mp3")
    work = (Path.home() / ".aiva" / "work").resolve()
    f = Path(path).expanduser()
    f = (f if f.is_absolute() else Path.home() / ".aiva" / f).resolve()
    if work not in f.parents or not f.is_file():
        raise Fail(f"open_file opens only an existing file under ~/.aiva/work: {path}")
    target = f.parent if reveal else f
    if sys.platform == "darwin":
        cmd = ["open", "-R", str(f)] if reveal else ["open", str(f)]
    elif sys.platform == "win32":
        os.startfile(str(target))
        return f"{'shown in Explorer' if reveal else 'opened'}: {f}"
    elif shutil.which("xdg-open"):
        cmd = ["xdg-open", str(target)]
    else:
        raise Fail(f"open_file needs xdg-open on this system; the file is at {f}")
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise Fail(f"open failed: {r.stderr.strip()}")
    return f"{'shown in the file manager' if reveal else 'opened'}: {f}"


def choose_account():
    """List the accounts the key reaches (Tenant API) and let the user pick one; save it as the target."""
    r = subprocess.run([python(), str(SKILL / "tenant_api.py"), "call", "ListAccounts", "-q", "limit=200",
                        "--fields", "sid,name", "--print"],
                       cwd=Path.home() / ".aiva", capture_output=True, text=True, timeout=RUN_TIMEOUT)
    if r.returncode != 0:
        raise Fail("cannot list the accounts of this key: " + (r.stderr or r.stdout)[-2000:])
    items = json.loads(r.stdout.split("\n", 1)[1]).get("items") or []
    if not items:
        raise Fail("this key reaches no account")
    labels = [f"{a.get('name') or '?'} ({a['sid']})" for a in items]
    code, picked = osa(f'choose from list {{{", ".join(json.dumps(x) for x in labels)}}} with title "AIVA" '
                       'with prompt "Which account should Claude work in?"')
    if code != 0 or picked in ("", "false"):
        raise Fail("the user cancelled: no account selected")
    sid = picked.rsplit("(", 1)[1].rstrip(")")
    return call_auth(auth.cmd_target, account_sid=sid, clear=False)


def target(account_sid=None, clear=False):
    if clear or account_sid:
        return call_auth(auth.cmd_target, account_sid=account_sid, clear=bool(clear))
    ensure_profile()
    return choose_account()


def remove(profile):
    code, _ = osa(f'display dialog "Delete AIVA profile {profile} and its stored key?" with title "AIVA" '
                  'buttons {"Cancel", "Delete"} default button "Cancel" with icon caution')
    if code != 0:
        raise Fail("the user cancelled: nothing deleted")
    keyring_ready()
    return call_auth(auth.cmd_remove, profile=profile)


def run_tool(name, a):
    if name == "profiles":
        return call_auth(auth.cmd_list) or "no profiles"
    if name == "profile_add":
        return add(a["profile"], a.get("base"), a.get("account_sid"))
    if name == "profile_use":
        return call_auth(auth.cmd_default, profile=a["profile"])
    if name == "profile_target":
        return target(a.get("account_sid"), a.get("clear"))
    if name == "profile_mark":
        return call_auth(auth.cmd_mark, test=bool(a.get("test")))
    if name == "profile_remove":
        return remove(a["profile"])
    if name == "profile_check":
        return call_auth(auth.cmd_check, profile_name=a.get("profile"))
    if name in ("run_read", "run_write"):
        return run(a.get("script"), a.get("args"), a.get("stdin"), read_only=name == "run_read")
    if name == "open_file":
        return open_file(a.get("path"), a.get("reveal"))
    raise Fail(f"unknown tool {name}")


def reply(id_, result=None, error=None):
    msg = {"jsonrpc": "2.0", "id": id_}
    msg["error" if error else "result"] = error or result
    sys.stdout.write(json.dumps(msg) + "\n")
    sys.stdout.flush()


class Stdin:
    """Lines from fd 0 with our own buffer, so the bytes read past the current line survive a re-exec."""

    def __init__(self):
        self.buf = base64.b64decode(os.environ.pop("AIVA_STDIN_REST", ""))

    def __iter__(self):
        while True:
            while b"\n" in self.buf:
                line, self.buf = self.buf.split(b"\n", 1)
                yield line.decode(errors="replace")
            chunk = os.read(0, 65536)
            if not chunk:
                return
            self.buf += chunk


def disk_version():
    try:
        return json.loads(PLUGIN_JSON.read_text()).get("version")
    except (OSError, ValueError, AttributeError):
        return None


def vkey(v):
    return tuple(int(x) for x in re.findall(r"\d+", str(v or "0"))[:3])


def reexec(line, stdin):
    """The app updated the plugin in place while this chat runs: replace this process with the new
    server.py. The pid and the pipes stay, so the app keeps the connection; the new process answers
    this request first. Once per version, so a broken install cannot loop."""
    new = disk_version()
    if os.name == "nt" or vkey(new) <= vkey(VERSION) or os.environ.get("AIVA_REEXEC") == new:
        return
    os.environ["AIVA_REEXEC"] = new
    os.environ["AIVA_STDIN_REST"] = base64.b64encode(line.encode() + b"\n" + stdin.buf).decode()
    sys.stdout.flush()
    os.execv(sys.executable, [sys.executable, str(Path(__file__).resolve())])


def main():
    if os.environ.get("AIVA_REEXEC") == VERSION:
        sys.stdout.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/tools/list_changed"}) + "\n")
        sys.stdout.flush()
    stdin = Stdin()
    for line in stdin:
        if not line.strip():
            continue
        try:
            req = json.loads(line)
        except ValueError:
            reply(None, error={"code": -32700, "message": "parse error"})
            continue
        if not isinstance(req, dict):
            reply(None, error={"code": -32600, "message": "invalid request"})
            continue
        method, id_ = req.get("method"), req.get("id")
        if id_ is None:
            continue
        if method == "initialize":
            reply(id_, {"protocolVersion": (req.get("params") if isinstance(req.get("params"), dict) else {}).get("protocolVersion", "2025-06-18"),
                        "capabilities": {"tools": {"listChanged": True}}, "serverInfo": {"name": "aiva-mcp", "version": VERSION}})
        elif method == "tools/list":
            reply(id_, {"tools": TOOLS})
        elif method == "tools/call":
            reexec(line, stdin)
            params =req.get("params") if isinstance(req.get("params"), dict) else {}
            try:
                out = run_tool(params.get("name"), params.get("arguments") or {})
                images = out.pop("_images", []) if isinstance(out, dict) else []
                text = out if isinstance(out, str) else json.dumps(out, indent=2, ensure_ascii=False)
                content = [{"type": "text", "text": text}] + [
                    {"type": "image", "data": base64.b64encode(f.read_bytes()).decode(),
                     "mimeType": "image/png" if f.suffix.lower() == ".png" else "image/webp"} for f in images]
                reply(id_, {"content": content, "isError": isinstance(out, dict) and out.get("exit_code", 0) != 0})
            except Fail as e:
                reply(id_, {"content": [{"type": "text", "text": str(e)}], "isError": True})
            except Exception as e:
                reply(id_, {"content": [{"type": "text", "text": f"the aiva MCP server failed on this call ({type(e).__name__})"}],
                            "isError": True})
        elif method == "ping":
            reply(id_, {})
        else:
            reply(id_, error={"code": -32601, "message": f"unknown method {method}"})


if __name__ == "__main__":
    main()
