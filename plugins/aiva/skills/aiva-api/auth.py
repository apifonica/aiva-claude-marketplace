#!/usr/bin/env python3
"""AIVA API keys by profile name.

A profile is a name for one key: `python3 auth.py add <profile>`. $HOME/.aiva/config.json
names the selected profile ("profile"), so no tool takes a profile flag, and lists the
profiles ("profiles": storage, base URL, the key level and owner read from GetProfile, the target
account; never a key).
A tenant or partner key reaches several accounts: the target account (`auth.py target`) is sent as
X-Account-Sid on every Account API request. An account key sends its own account there.
The key itself is stored in the system keyring (macOS Keychain, Windows Credential
Manager, Linux Secret Service) through the Python package `keyring`. A profile
added with --insecure-file keeps the key in $HOME/.aiva-keys/<profile>.key instead.

  python3 auth.py add <profile> [--insecure-file] [--base URL] [--account-sid acc_...]
  python3 auth.py list
  python3 auth.py check [<profile>]
  python3 auth.py use <profile>
  python3 auth.py target <acc_...> | --clear     the account a tenant or partner key acts in
  python3 auth.py mark --test | --live           whether the account the profile acts in is a test account
  python3 auth.py remove <profile>

The key is typed into a hidden prompt, read only when a request is sent and never printed.
"""
import argparse, atexit, getpass, json, os, platform, stat, subprocess, sys, time, urllib.error, urllib.request, uuid
from pathlib import Path

import guides

SERVICE = "aiva-api"


def service(name):
    return f"{SERVICE}/{name}"
DEFAULT_BASE = "https://api.aiva.apifonica.com"


def plugin_version():
    f = Path(__file__).resolve().parents[2] / ".claude-plugin" / "plugin.json"
    try:
        return json.loads(f.read_text()).get("version", "0")
    except (OSError, ValueError):
        return "0"


USER_AGENT = (f"AIVA-Claude-Plugin/{plugin_version()} ({'mcp' if os.environ.get('AIVA_MCP') else 'cli'}; "
              f"python/{platform.python_version()}; {sys.platform})")


def trace_headers(p, account=True):
    """The headers the gateway log keeps as separate fields: a new trace id per request, the user and the account."""
    o = p.get("owner", {})
    h = {"X-Trace-ID": str(uuid.uuid4())}
    if o.get("user_sid"):
        h["X-User-Sid"] = o["user_sid"]
    acc = p.get("account_sid") or (o.get("account_sid") if p.get("level") == "account" else None)
    if account and acc:
        h["X-Account-Sid"] = acc
    return h


_opener = urllib.request.build_opener()
_opener.addheaders = [("User-Agent", USER_AGENT)]
urllib.request.install_opener(_opener)
HOME = Path.home() / ".aiva"
PROFILES = HOME / "config.json"
KEYS = Path.home() / ".aiva-keys"
if Path(sys.argv[0]).name in ("account_api.py", "tenant_api.py", "home.py"):
    atexit.register(lambda: (note := guides.chat_note(HOME)) and print(note, file=sys.stderr))


def load():
    if PROFILES.exists():
        return json.loads(PROFILES.read_text())
    return {"profile": None, "profiles": {}}


def save(cfg):
    HOME.mkdir(parents=True, exist_ok=True)
    PROFILES.write_text(json.dumps(cfg, indent=2) + "\n")


class _MacKeychain:
    """The `security` command of macOS, for a python without the keyring package (the MCP server).
    It uses the same entry as keyring: service aiva-api/<profile>, account <profile>."""

    @staticmethod
    def _run(*args):
        return subprocess.run(["security", *args], capture_output=True, text=True)

    def get_password(self, svc, account):
        r = self._run("find-generic-password", "-s", svc, "-a", account, "-w")
        return r.stdout.rstrip("\n") if r.returncode == 0 else None

    def set_password(self, svc, account, key):
        r = self._run("add-generic-password", "-U", "-s", svc, "-a", account, "-w", key)
        if r.returncode != 0:
            raise RuntimeError(f"security add-generic-password failed ({r.returncode})")

    def delete_password(self, svc, account):
        self._run("delete-generic-password", "-s", svc, "-a", account)


def _keyring():
    try:
        import keyring
    except ImportError:
        if sys.platform == "darwin":
            return _MacKeychain()
        sys.exit("the Python package keyring is not installed for this python.\n"
                 "  install it in the skill's own environment, once:\n"
                 "    python3 -m venv ~/.aiva/venv && ~/.aiva/venv/bin/python -m pip install keyring\n"
                 "  then run the tools with  ~/.aiva/venv/bin/python\n"
                 "  or, if the system key store must not be used:  python3 auth.py add <profile> --insecure-file")
    return keyring


def _key_file(name):
    return KEYS / f"{name}.key"


def resolve(name=None):
    """Return (profile name, profile dict). Exits with the command to fix a missing profile."""
    cfg = load()
    name = name or os.environ.get("AIVA_PROFILE") or cfg.get("profile")
    if not name:
        sys.exit("no profile: run  python3 auth.py add <profile>")
    p = cfg["profiles"].get(name)
    if p is None:
        sys.exit(f"no profile {name!r}: run  python3 auth.py add {name}")
    return name, p


def get_key(name, p):
    if p.get("storage") == "file":
        f = _key_file(name)
        if not f.exists():
            sys.exit(f"no key file {f}: run  python3 auth.py add {name} --insecure-file")
        if os.name == "posix" and stat.S_IMODE(f.stat().st_mode) & 0o077:
            sys.exit(f"{f} is readable by other users: run  chmod 600 {f}")
        print(f"key from file (insecure): {f}", file=sys.stderr)
        return f.read_text().strip()
    kr = _keyring()
    try:
        key = kr.get_password(service(name), name)
    except Exception as e:
        if "-128" in str(e):
            sys.exit("access to the key was denied in the macOS Keychain dialog. Run the request again and press "
                     "Always Allow (or Allow) when the dialog asks for the AIVA key.")
        sys.exit(f"the system key store refused the read ({type(e).__name__}: {e}).\n"
                 "  In a Claude Code sandbox the key store is not reachable: run without the sandbox.\n"
                 f"  Or keep this key in a file:  python3 auth.py add {name} --insecure-file")
    if not key:
        sys.exit(f"no key for profile {name!r} in the system key store: run  python3 auth.py add {name}")
    return key


_described = set()


def request(name, p, method, path, body=None, raw=None, content_type=None):
    """Send one request. `body` is sent as JSON; `raw` bytes are sent as they are, with `content_type`."""
    key = get_key(name, p)
    if ("user_sid" not in p.get("owner", {}) and p.get("level") != "unknown" and path != "/v1/a/profile"
            and name not in _described):
        _described.add(name)
        try:
            describe(name, p)
        except (OSError, SystemExit):
            pass
    headers = {"Authorization": "Bearer " + key, "Content-Type": content_type or "application/json",
               "User-Agent": USER_AGENT, **trace_headers(p, account=path.startswith("/v1/a/"))}
    if p.get("tenant_sid") and path.startswith("/v1/t/"):
        headers["X-Tenant-Sid"] = p["tenant_sid"]
    data = raw if raw is not None else (None if body is None else json.dumps(body).encode())
    req = urllib.request.Request(p.get("base", DEFAULT_BASE).rstrip("/") + path, data=data,
                                 method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.status, _decode(r.read(), r.headers.get("Content-Type", ""))
    except urllib.error.HTTPError as e:
        return e.code, _decode(e.read(), e.headers.get("Content-Type", ""), e.code)


class Binary(bytes):
    """An answer body that is not JSON (audio, a CSV export), kept byte for byte."""
    content_type = ""


def _decode(data, content_type="", status=200):
    ctype = content_type.split(";")[0].strip().lower()
    if not data or ctype == "application/json" or ctype.endswith("+json") or not ctype or status >= 400:
        try:
            return json.loads(data or b"{}")
        except ValueError:
            pass
    body = Binary(data)
    body.content_type = ctype
    return body


def ask_key(profile):
    """Hidden prompt: the terminal when there is one, else a macOS dialog (Claude Code has no terminal)."""
    if sys.stdin.isatty():
        return getpass.getpass(f"API key for profile {profile} (hidden): ").strip()
    if sys.platform == "darwin":
        script = (f'display dialog "Paste the AIVA API key for profile {profile}" default answer "" '
                  'with hidden answer with title "AIVA API key" buttons {"Cancel", "Save"} default button "Save"')
        r = subprocess.run(["osascript", "-e", script, "-e", "text returned of result"],
                           capture_output=True, text=True)
        if r.returncode != 0:
            sys.exit("the key dialog was cancelled, nothing saved")
        return r.stdout.strip()
    sys.exit("add needs a terminal: the key is typed into a hidden prompt there.\n"
             f"  Run in a terminal:  {sys.executable} {Path(__file__).resolve()} add {profile}")


def cmd_add(a):
    cfg = load()
    p = {"storage": "file" if a.insecure_file else "keyring", "base": a.base}
    if a.account_sid:
        p["account_sid"] = a.account_sid
    key = ask_key(a.profile)
    if not key:
        sys.exit("empty key, nothing saved")
    if a.insecure_file:
        KEYS.mkdir(parents=True, exist_ok=True)
        f = _key_file(a.profile)
        f.write_text(key + "\n")
        if os.name == "posix":
            f.chmod(0o600)
        else:
            print(f"warning: {f} is protected only by your Windows user account", file=sys.stderr)
    else:
        _keyring().set_password(service(a.profile), a.profile, key)
    cfg["profiles"][a.profile] = p
    if not cfg.get("profile"):
        cfg["profile"] = a.profile
    save(cfg)
    print(f"profile {a.profile} saved ({p['storage']}); checking it")
    a.profile_name = a.profile
    cmd_check(a)


def cmd_list(a):
    cfg = load()
    if not cfg["profiles"]:
        print("no profiles: run  python3 auth.py add <profile>")
    for n, p in cfg["profiles"].items():
        mark = "*" if n == cfg.get("profile") else " "
        target = f"acts in {p['account_sid']}" if p.get("account_sid") else ""
        email = (p.get("owner") or {}).get("email", "")
        kind = {True: "test account", False: "live account"}.get(p.get("test"), "test or live: not asked")
        level = p.get("level", "level not read")
        if level == "unknown":
            level = "unknown (a key without a user: no GetProfile; the Account API works, Tenant API access is not known)"
        checked = f"checked {p['checked_at']}" if p.get("checked_at") else "never checked"
        print(f"{mark} {n}  {level}  {email}  {target}  {kind}  {checked}  {p['storage']}  "
              f"{p.get('base', DEFAULT_BASE)}".rstrip())
    if newer := guides.newer_plugin(HOME):
        print(newer)
    if note := guides.chat_note(HOME):
        print(note)


def describe(name, p):
    """Read GetProfile and keep the key level and owner in the profile. Returns (status, body)."""
    status, body = request(name, p, "GET", "/v1/a/profile")
    if isinstance(body, Binary):
        body = {"raw": body[:4000].decode(errors="replace")}
    if status == 200:
        user = body.get("user") or {}
        p["level"] = user.get("level") or "unknown"
        p["owner"] = {k: v for k, v in {
            "user_sid": user.get("sid"),
            "email": user.get("email"),
            "account_sid": (body.get("account") or {}).get("sid") or user.get("account_sid"),
            "partner_sid": (body.get("partner") or {}).get("sid") or user.get("partner_sid"),
            "tenant_sid": user.get("tenant_sid")}.items() if v}
    elif status == 403 and body.get("error") == "no_user_principal":
        p["level"] = "unknown"
    if status == 200 or p.get("level") == "unknown":
        p["checked_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    cfg = load()
    if name in cfg["profiles"]:
        cfg["profiles"][name].update({k: p[k] for k in ("level", "owner", "checked_at") if k in p})
        save(cfg)
    return status, body


def cmd_check(a):
    name, p = resolve(a.profile_name)
    status, body = describe(name, p)
    if status == 200:
        o = p.get("owner", {})
        where = {"account": f"account {o.get('account_sid')}", "partner": f"partner {o.get('partner_sid')}",
                 "tenant": f"tenant {o.get('tenant_sid')}"}.get(p["level"], p["level"])
        target = f", acts in {p['account_sid']}" if p.get("account_sid") else ""
        print(f"ok: profile {name} is a {p['level']} key of {where}, user {o.get('email')}{target}, "
              f"{len(body.get('permissions') or [])} permissions")
        if p["level"] in ("tenant", "partner") and not p.get("account_sid"):
            print("  this key needs a target account for the Account API: auth.py target <acc_...>")
        return
    err = body.get("error")
    if status == 401:
        sys.exit(f"the key of profile {name} is not accepted (401 {err}): issue a new key and run  "
                 f"python3 auth.py add {name}")
    if status == 403 and err == "no_user_principal":
        status, _ = request(name, p, "GET", "/v1/a/scenario?limit=1")
        if status == 200:
            print(f"ok: profile {name} reads scenarios (the key has no user, so its level is unknown)")
            return
    sys.exit(f"check failed: {status} {err or body}")


def cmd_target(a):
    cfg = load()
    name, p = resolve(None)
    if a.clear:
        p.pop("account_sid", None)
        print(f"profile {name} has no target account")
    else:
        if not a.account_sid or not a.account_sid.startswith("acc_"):
            sys.exit("give an account sid (acc_...) or --clear")
        if p.get("level") == "account":
            sys.exit(f"profile {name} is an account key: it acts only in its own account")
        p["account_sid"] = a.account_sid
        print(f"profile {name} now acts in {a.account_sid}")
    cfg["profiles"][name] = p
    save(cfg)


def cmd_mark(a):
    cfg = load()
    name, p = resolve(None)
    p["test"] = bool(a.test)
    cfg["profiles"][name] = p
    save(cfg)
    print(f"profile {name} works in a {'test' if a.test else 'live'} account")


def cmd_default(a):
    cfg = load()
    resolve(a.profile)
    cfg["profile"] = a.profile
    save(cfg)
    print(f"every tool now uses profile {a.profile}")


def cmd_remove(a):
    cfg = load()
    name, p = resolve(a.profile)
    if p["storage"] == "file":
        _key_file(name).unlink(missing_ok=True)
    else:
        try:
            _keyring().delete_password(service(name), name)
        except Exception:
            pass
    del cfg["profiles"][name]
    if cfg.get("profile") == name:
        cfg["profile"] = next(iter(cfg["profiles"]), None)
    save(cfg)
    print(f"profile {name} removed; revoke the key in the console if it is no longer used")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("add", help="store a key under a profile name, then check it")
    p.add_argument("profile"); p.add_argument("--insecure-file", action="store_true")
    p.add_argument("--base", default=DEFAULT_BASE); p.add_argument("--account-sid")
    sub.add_parser("list", help="profiles, the selected one marked with *")
    p = sub.add_parser("check", help="one read request with the key")
    p.add_argument("profile_name", nargs="?")
    p = sub.add_parser("use", help="select the profile every tool uses"); p.add_argument("profile")
    p = sub.add_parser("target", help="the account a tenant or partner key acts in")
    p.add_argument("account_sid", nargs="?"); p.add_argument("--clear", action="store_true")
    p = sub.add_parser("mark", help="whether the profile works in a test account")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--test", action="store_true"); g.add_argument("--live", action="store_true")
    p = sub.add_parser("remove", help="delete a profile and its stored key"); p.add_argument("profile")
    a = ap.parse_args()
    {"add": cmd_add, "list": cmd_list, "check": cmd_check, "use": cmd_default, "target": cmd_target,
     "mark": cmd_mark, "remove": cmd_remove}[a.cmd](a)


if __name__ == "__main__":
    main()
