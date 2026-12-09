"""OpenAPI client core for the AIVA API, shared by account_api.py and tenant_api.py.

The client reads the specification from the server (`/v1/<scope>/openapi.yaml`, public), keeps it
in $HOME/.aiva/cache/<host>/ (one copy, fetched again after 24 hours), and checks every request before sending:
the operation must exist, path and required query parameters must be filled and known, and the JSON
body must match the request schema with no field the schema does not name. A request that fails the
check is not sent.
"""
import copy
import json, os, re, sys, time, urllib.error, urllib.parse, urllib.request
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import auth

REFRESH_SECONDS = 24 * 3600


class RequestRefused(Exception):
    pass


def multipart(form, files):
    """Encode text fields and files as multipart/form-data; returns (bytes, content type)."""
    import mimetypes, uuid
    b = uuid.uuid4().hex
    out = bytearray()
    for name, value in form.items():
        out += f'--{b}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
    for name, path in files.items():
        ctype = mimetypes.guess_type(path)[0] or "application/octet-stream"
        out += (f'--{b}\r\nContent-Disposition: form-data; name="{name}"; filename="{os.path.basename(path)}"\r\n'
                f'Content-Type: {ctype}\r\n\r\n').encode() + Path(path).read_bytes() + b"\r\n"
    out += f"--{b}--\r\n".encode()
    return bytes(out), f"multipart/form-data; boundary={b}"


def _deps():
    try:
        import yaml, jsonschema, referencing
    except ImportError:
        sys.exit("missing packages: run  ~/.aiva/venv/bin/python -m pip install pyyaml jsonschema")
    return yaml, jsonschema, referencing


class Client:
    def __init__(self, scope, profile=None, work=None):
        self.scope = scope
        self.work = Path(work).expanduser() if work else None
        self.out = None
        self.profile_name, self.profile = auth.resolve(profile)
        self.base = self.profile.get("base", auth.DEFAULT_BASE).rstrip("/")
        self.spec = self._load_spec()
        self.version = self.spec["info"]["version"]
        self.ops = {}
        for path, item in self.spec["paths"].items():
            for method, op in item.items():
                if isinstance(op, dict) and "operationId" in op:
                    self.ops[op["operationId"]] = (method.upper(), path, op)

    def _load_spec(self):
        yaml, _, _ = _deps()
        cache = Path.home() / ".aiva" / "cache" / urllib.parse.urlparse(self.base).netloc
        cache.mkdir(parents=True, exist_ok=True)
        current = cache / f"openapi-{self.scope}.yaml"
        if not current.exists() or time.time() - current.stat().st_mtime > REFRESH_SECONDS:
            try:
                text = urllib.request.urlopen(f"{self.base}/v1/{self.scope}/openapi.yaml", timeout=60).read()
                spec = yaml.safe_load(text)
                if not isinstance(spec, dict) or not isinstance(spec.get("paths"), dict):
                    raise ValueError("the downloaded file is not an API specification")
                tmp = current.with_name(current.name + ".new")
                tmp.write_bytes(text)
                tmp.replace(current)
            except (urllib.error.URLError, OSError, ValueError, yaml.YAMLError) as e:
                if not current.exists():
                    sys.exit(f"cannot read the API specification: {e}")
                print(f"specification not refreshed ({e}); using the cached one", file=sys.stderr)
        return yaml.safe_load(current.read_text())

    def find(self, text):
        """Operations whose id, path and summary together contain every word of the text, in any order."""
        words = text.lower().split()
        return [(oid, m, p, op.get("summary", "")) for oid, (m, p, op) in sorted(self.ops.items())
                if all(w in f"{oid} {p} {op.get('summary', '')}".lower() for w in words)]

    def params(self, operation):
        """The parameters of an operation, $ref resolved, without the X-Account-Sid header."""
        method, path, op = self.ops[operation]
        out = [self._resolve(x) for x in (self.spec["paths"][path].get("parameters") or []) + (op.get("parameters") or [])]
        return [x for x in out if not (x.get("in") == "header" and x.get("name") == "X-Account-Sid")]

    def _check_params(self, operation, path_params, query):
        prm = self.params(operation)
        names = {w: {x["name"] for x in prm if x.get("in") == w} for w in ("path", "query")}
        for given, where, other, flag in ((path_params, "path", "query", "-q"), (query, "query", "path", "-p")):
            for n in (given or {}):
                if n in names[where]:
                    continue
                hint = (f"; it is a {other} parameter: use {flag} {n}=…" if n in names[other] else
                        f"; {where} parameters: {', '.join(sorted(names[where])) or 'none'}")
                raise RequestRefused(f"{operation} has no {where} parameter {n}{hint}")
        missing = [x["name"] for x in prm if x.get("in") == "query" and x.get("required") and x["name"] not in (query or {})]
        if missing:
            raise RequestRefused(f"{operation} needs query parameters: " + ", ".join(f"-q {n}=…" for n in missing))

    def check(self, operation, path_params=None, body=None, parts=None, query=None):
        """Raise RequestRefused when the request does not match the specification."""
        _, jsonschema, referencing = _deps()
        _fill_null_properties(body)
        if CREDENTIAL_OPS.search(operation) and isinstance(body, dict) and body.get("headers"):
            raise RequestRefused(f"{operation} with headers: the headers of an SMS provider hold its credentials, "
                                 "and they never pass through the chat. The user sets them in the console: "
                                 "Setup → SMS providers.")
        if operation in ("CreateAgent", "PatchAgent", "PatchCommunicationResult") and isinstance(body, dict):
            targets = (body.get("communication_result") or {}).get("targets") or []
            urls = [x.get("url") for x in targets if isinstance(x, dict)] + [body.get("target_url")]
            if any(isinstance(u, str) and "?" in u for u in urls):
                raise RequestRefused(f"{operation} with a target URL that has a query: the query usually holds a "
                                     "token, and it never passes through the chat. The user adds the URL in the "
                                     "console: Edit agent → Results → Target URL.")
        if operation not in self.ops:
            near = [o for o in self.ops if operation.lower() in o.lower()][:5]
            raise RequestRefused(f"no operation {operation} in API {self.version}" +
                                 (f"; close: {', '.join(near)}" if near else ""))
        method, path, op = self.ops[operation]
        missing = [n for n in re.findall(r"{([^}]+)}", path) if n not in (path_params or {})]
        if missing:
            raise RequestRefused(f"{operation} needs path parameters: {', '.join(missing)}")
        self._check_params(operation, path_params, query)
        rb = self._resolve(op.get("requestBody"))
        content = (rb or {}).get("content") or {}
        if parts is not None:
            mp = (content.get("multipart/form-data") or {}).get("schema")
            if mp is None:
                raise RequestRefused(f"{operation} takes no multipart body; send --body JSON")
            mp = self._resolve(mp)
            missing = [n for n in mp.get("required", []) if n not in parts]
            if missing:
                raise RequestRefused(f"{operation} needs multipart parts: {', '.join(missing)}")
            unknown = [n for n in parts if n not in (mp.get("properties") or {})]
            if unknown:
                raise RequestRefused(f"{operation} has no multipart parts: {', '.join(unknown)}")
            return method, path
        if rb and body is None and rb.get("required"):
            raise RequestRefused(f"{operation} needs a request body" +
                                 (" (multipart: use --file / --form)" if "multipart/form-data" in content else ""))
        schema = (((rb or {}).get("content") or {}).get("application/json") or {}).get("schema")
        if schema is not None and body is not None:
            resource = referencing.Resource.from_contents(self.spec, default_specification=
                                                          referencing.jsonschema.DRAFT202012)
            registry = referencing.Registry().with_resource("spec", resource)
            validator = jsonschema.Draft202012Validator(_anchor(schema), registry=registry)
            errors = sorted(validator.iter_errors(body), key=lambda e: list(e.absolute_path))
            if errors:
                lines = [_explain(e) for e in errors[:10]]
                raise RequestRefused(f"{operation} body does not match API {self.version}:\n" + "\n".join(lines))
            top = self._resolve(schema)
            if isinstance(body, dict) and "properties" in top and "additionalProperties" not in top:
                unknown = [k for k in body if k not in top["properties"]]
                if unknown:
                    raise RequestRefused(f"{operation} body has fields the API does not name: {', '.join(unknown)} "
                                         f"(the server ignores them); fields: {', '.join(top['properties'])}")
        return method, path

    def guard(self, method="GET", operation=None):
        """Refuse a request the key level cannot make, before it is sent."""
        stores_nothing = operation in self.ops and self.ops[operation][2].get("x-stores-nothing") is True
        if os.environ.get("AIVA_READ_ONLY") and method.upper() != "GET" and not stores_nothing:
            raise RequestRefused(f"{method.upper()} is a write: this run is read only (MCP run_read); "
                                 "send it with run_write after the user's yes")
        level = self.profile.get("level")
        if self.scope == "a" and level in ("tenant", "partner") and not self.profile.get("account_sid"):
            raise RequestRefused(
                f"needs a target account: profile {self.profile_name} is a {level} key, and the Account API "
                "needs X-Account-Sid for it. List the accounts with  tenant_api.py call ListAccounts, then "
                "auth.py target <acc_...>, or pass --account-sid <acc_...> for one call")
        if self.scope == "t" and level == "account":
            raise RequestRefused(f"profile {self.profile_name} is an account key: the Tenant API needs a "
                                 "tenant or partner key")

    def expand(self, schema, depth=4, seen=()):
        """The schema with $ref replaced by the referenced schema, down to `depth` levels."""
        if isinstance(schema, list):
            return [self.expand(x, depth, seen) for x in schema]
        if not isinstance(schema, dict):
            return schema
        if "$ref" in schema:
            name = schema["$ref"].rsplit("/", 1)[-1]
            if depth <= 0 or name in seen:
                return {"$ref": name}
            return self.expand(self._resolve(schema), depth - 1, seen + (name,))
        return {k: self.expand(v, depth, seen) for k, v in schema.items()}

    def body_field_types(self, operation, parts):
        """The JSON types the request schema of an operation allows at a dotted body path; empty when unknown."""
        if operation not in self.ops:
            return set()
        op = self.ops[operation][2]
        schema = ((self._resolve(op.get("requestBody")) or {}).get("content") or {}).get("application/json", {}).get("schema")

        def variants(s):
            s = self._resolve(s)
            if not isinstance(s, dict):
                return []
            out = [s]
            for key in ("allOf", "oneOf", "anyOf"):
                for sub in s.get(key) or []:
                    out += variants(sub)
            return out

        for part in parts:
            nxt = None
            for v in variants(schema):
                if part.isdigit() and isinstance(v.get("items"), dict):
                    nxt = v["items"]
                elif part in (v.get("properties") or {}):
                    nxt = v["properties"][part]
                if nxt is not None:
                    break
            if nxt is None:
                return set()
            schema = nxt
        types = set()
        for v in variants(schema):
            t = v.get("type")
            types |= set(t) if isinstance(t, list) else ({t} if t else set())
        return types

    def _resolve(self, schema):
        while isinstance(schema, dict) and "$ref" in schema:
            node = self.spec
            for part in schema["$ref"].lstrip("#/").split("/"):
                node = node[part]
            schema = node
        return schema

    def call(self, operation, path_params=None, query=None, body=None, form=None, files=None):
        parts = None if form is None and files is None else {**(form or {}), **(files or {})}
        method, path = self.check(operation, path_params, body, parts, query)
        self.guard(method, operation)
        url_path = path
        for k, v in (path_params or {}).items():
            url_path = url_path.replace("{" + k + "}", urllib.parse.quote(str(v), safe=""))
        if query:
            url_path += "?" + urllib.parse.urlencode(query, doseq=True)
        if parts is not None:
            raw, ctype = multipart(form or {}, files or {})
            status, resp = auth.request(self.profile_name, self.profile, method, url_path, raw=raw, content_type=ctype)
            body = {"multipart": {**(form or {}), **{k: f"<file {v}>" for k, v in (files or {}).items()}}}
        else:
            status, resp = auth.request(self.profile_name, self.profile, method, url_path, body)
        return self._finish(operation, method, url_path, body, status, resp)

    def _finish(self, operation, method, url_path, body, status, resp):
        n = self._next_number() if self.work else None
        if isinstance(resp, auth.Binary):
            resp = self._save_binary(operation, n, resp)
        resp = hide_credentials(operation, store_issued_secret(operation, resp))
        if self.work:
            self._log(n, operation, method, url_path, body, status, resp)
        self._recheck_level(status, resp)
        return status, resp

    def _next_number(self, folder=None):
        """One more than the largest number in the work folder, so a deleted file never makes a new one
        overwrite an old one."""
        folder = folder or self.work
        folder.mkdir(parents=True, exist_ok=True)
        nums = [int(m.group(1)) for f in folder.iterdir() if (m := re.match(r"^(\d+)-", f.name))]
        return max(nums, default=0) + 1

    def _save_binary(self, operation, n, data):
        """A body that is not JSON (audio, a CSV export) goes to its own file byte for byte: to --out when
        given, else next to the request record. The answer names the file instead of holding the bytes."""
        import mimetypes
        ext = {"audio/mpeg": ".mp3", "audio/mp3": ".mp3", "audio/wav": ".wav", "audio/x-wav": ".wav",
               "audio/wave": ".wav", "audio/ogg": ".ogg", "text/csv": ".csv", "text/plain": ".txt"}.get(
            data.content_type) or mimetypes.guess_extension(data.content_type or "") or ".bin"
        if self.out:
            f = Path(self.out).expanduser()
            f.parent.mkdir(parents=True, exist_ok=True)
        else:
            folder = self.work or (Path.home() / ".aiva" / "work" / "calls")
            folder.mkdir(parents=True, exist_ok=True)
            f = folder / f"{n or self._next_number(folder):03d}-{operation}{ext}"
        f.write_bytes(data)
        out = {"file": str(f.resolve()), "content_type": data.content_type or "unknown", "bytes": len(data)}
        self.last_file = out
        if data.content_type.startswith("text/") or "json" in data.content_type or "html" in data.content_type:
            out["text"] = data[:4000].decode(errors="replace")
        return out

    def _recheck_level(self, status, resp):
        """A 403 or scope_conflict can mean the key's user changed level: read GetProfile again."""
        if status != 403 and not (isinstance(resp, dict) and resp.get("error") == "scope_conflict"):
            return
        before = self.profile.get("level")
        override = self.profile.get("account_sid")
        auth.describe(self.profile_name, dict(auth.load()["profiles"].get(self.profile_name, self.profile)))
        after = auth.load()["profiles"].get(self.profile_name, {}).get("level")
        self.profile["account_sid"] = override
        if after and after != before:
            print(f"note: profile {self.profile_name} is now a {after} key (was {before}); "
                  "the saved level is updated, check the request again", file=sys.stderr)

    def request(self, method, path, body=None):
        """Send by method and path (query allowed): the operation is found in the specification first."""
        bare = path.split("?", 1)[0]
        for oid, (m, tpl, _) in self.ops.items():
            if m != method.upper():
                continue
            names = re.findall(r"{([^}]+)}", tpl)
            rx = "^" + re.sub(r"\\{[^}]+\\}", "([^/]+)", re.escape(tpl)) + "$"
            hit = re.match(rx, bare)
            if hit:
                q = dict(urllib.parse.parse_qsl(path.split("?", 1)[1])) if "?" in path else None
                self.check(oid, dict(zip(names, hit.groups())), body, query=q)
                self.guard(method, oid)
                status, resp = auth.request(self.profile_name, self.profile, method.upper(), path, body)
                return self._finish(oid, method.upper(), path, body, status, resp)
        raise RequestRefused(f"no operation {method.upper()} {bare} in API {self.version}")

    def _log(self, n, operation, method, url_path, body, status, resp):
        """Write the request and the answer as file number n of the work folder (never the key)."""
        rec = {"time": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "base": self.base, "profile": self.profile_name,
               "api": self.version, "operation": operation,
               "request": {"method": method, "path": url_path, "body": hide_credentials(operation, copy.deepcopy(body))},
               "status": status, "response": resp}
        f = self.work / f"{n:03d}-{operation}.json"
        f.write_text(json.dumps(rec, ensure_ascii=False, indent=2) + "\n")
        self.last_log = f


def outside_keys(path):
    """A path the client reads or writes, refused when it is inside the key folder."""
    keys = auth.KEYS.resolve()
    p = Path(path).expanduser().resolve()
    if p == keys or keys in p.parents:
        raise RequestRefused(f"{path} is inside {keys}: the client never reads or writes the key folder")
    return path


ISSUE_KEY_OPS = re.compile(r"^Issue\w*APIKey$")
ISSUED_DIR = Path.home() / ".aiva-keys" / "issued"


def store_issued_secret(operation, data):
    """The secret of a new API key, written to $HOME/.aiva-keys/issued/<operation>-<key id>.key (mode 600)
    and replaced in the answer by that path: the secret is returned once, and it never passes through
    the chat or the work folder."""
    if not ISSUE_KEY_OPS.match(operation) or not isinstance(data, dict) or not data.get("secret"):
        return data
    ISSUED_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(ISSUED_DIR.parent, 0o700)
    os.chmod(ISSUED_DIR, 0o700)
    name = re.sub(r"[^A-Za-z0-9_.-]", "_", str(data.get("id") or time.strftime("%Y%m%d-%H%M%S")))
    f = ISSUED_DIR / f"{operation}-{name}.key"
    fd = os.open(f, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as out:
        out.write(data["secret"] + "\n")
    return {**data, "secret": f"*** saved to ~/{f.relative_to(Path.home())}"}


CREDENTIAL_OPS = re.compile(r"SmsProvider")
HIDDEN = "*** set in the console: Setup → SMS providers"
TARGET_OPS = re.compile(r"Agent|CommunicationResult|ResultDeliveries")


def hide_target_queries(data):
    """The query of each result target URL (`url`, `target_url`), replaced: it usually holds a token."""
    if isinstance(data, list):
        return [hide_target_queries(x) for x in data]
    if not isinstance(data, dict):
        return data
    return {k: (v.split("?", 1)[0] + "?***" if k in ("url", "target_url") and isinstance(v, str) and "?" in v
                else hide_target_queries(v)) for k, v in data.items()}


def hide_credentials(operation, data):
    """The header values and the body template of an SMS provider, and the query of a result target URL,
    replaced before the answer is printed or saved: they hold credentials."""
    if TARGET_OPS.search(operation):
        data = hide_target_queries(data)
    if not CREDENTIAL_OPS.search(operation):
        return data
    if isinstance(data, list):
        return [hide_credentials(operation, x) for x in data]
    if not isinstance(data, dict):
        return data
    out = {}
    for k, v in data.items():
        if k == "headers" and isinstance(v, list):
            out[k] = [{**h, "value": HIDDEN} if isinstance(h, dict) and "value" in h else h for h in v]
        elif k == "body_template" and v:
            out[k] = HIDDEN
        else:
            out[k] = hide_credentials(operation, v)
    return out


def _explain(e):
    """One line per error: the path and the reason. For oneOf/anyOf, the closest branch's error."""
    while e.validator in ("oneOf", "anyOf") and e.context:
        e = max(e.context, key=lambda c: (len(c.absolute_path), c.validator != "type"))
    msg = e.message if len(e.message) <= 300 else e.message[:300] + " …"
    return f"  {'/'.join(map(str, e.absolute_path)) or '(body)'}: {msg}"


def _fill_null_properties(body):
    """The server answers `properties: null` for a brick with no properties (End), and the request
    schema needs an object there; send {} so a read scenario can be sent back unchanged."""
    bricks = ((body or {}).get("constructor") or {}).get("bricks") if isinstance(body, dict) else None
    if not isinstance(bricks, dict):
        return body
    filled = []
    for kind, versions in bricks.items():
        for items in (versions or {}).values() if isinstance(versions, dict) else ():
            for b in items or ():
                if isinstance(b, dict) and "properties" in b and b["properties"] is None:
                    b["properties"] = {}
                    filled.append(f"{kind} {b.get('id', '?')}")
    if filled:
        print(f"note: properties null sent as {{}} for brick(s): {', '.join(filled)}", file=sys.stderr)
    return body


def _rows(resp):
    """The rows of a list answer: a bare array, or the `items` of an object; None for any other answer."""
    if isinstance(resp, list):
        return resp
    if isinstance(resp, dict) and isinstance(resp.get("items"), list):
        return resp["items"]
    return None


def _pick(resp, fields, unique=False):
    """Keep only the named top-level fields of an object, or of every row of a list answer; with unique,
    drop repeated rows."""
    keep = lambda o: {k: o[k] for k in fields if k in o} if isinstance(o, dict) else o
    if _rows(resp) is not None:
        rows, seen = [], set()
        for x in _rows(resp):
            row = keep(x)
            sig = json.dumps(row, sort_keys=True, ensure_ascii=False)
            if not unique or sig not in seen:
                seen.add(sig)
                rows.append(row)
        if isinstance(resp, list):
            return rows
        out = {**{k: v for k, v in resp.items() if k != "items"}, "items": rows}
        if len(rows) < len(resp["items"]):
            out["duplicates_dropped"] = len(resp["items"]) - len(rows)
        return out
    return keep(resp)


GLOBAL_OPTS = ("--profile", "--account-sid", "--work")
PRINT_LIMIT = 8000


def _home_rel(f):
    """A path under ~/.aiva as `work/...`, the form run and home.py take; any other path as it is."""
    try:
        return str(Path(f).resolve().relative_to((Path.home() / ".aiva").resolve()))
    except ValueError:
        return str(f)


def _summary(resp, size):
    """A long answer in short: its size, its top-level fields, and one line per row of a list."""
    lines = [f"long answer ({size} characters), not printed; the whole answer is in the saved file (below)"]
    rows = _rows(resp)
    if isinstance(resp, list):
        lines.append(f"rows: {len(rows)}")
    if isinstance(resp, dict) or rows is not None:
        if isinstance(resp, dict):
            lines.append("fields: " + ", ".join(f"{k}={v!r}" if not isinstance(v, (dict, list)) else f"{k}[{len(v)}]"
                                            for k, v in resp.items()))
        for r in (rows or [])[:100]:
            if isinstance(r, dict):
                known = [str(r[k]) for k in ("id", "sid", "name", "status", "version", "is_published", "updated_at") if k in r]
                lines.append("  " + "  ".join(known or [f"{k}={v}" for k, v in r.items()
                                                         if not isinstance(v, (dict, list))][:3]))
        if rows and len(rows) > 100:
            lines.append(f"  … {len(rows) - 100} more rows")
    return "\n".join(lines)


def _globals_first(argv):
    """Let the global options stand anywhere: move them in front of the subcommand."""
    front, rest, i = [], [], 0
    while i < len(argv):
        a = argv[i]
        if a in GLOBAL_OPTS and i + 1 < len(argv):
            front += [a, argv[i + 1]]
            i += 2
            continue
        if a.split("=", 1)[0] in GLOBAL_OPTS and "=" in a:
            front.append(a)
        else:
            rest.append(a)
        i += 1
    return front + rest


def _anchor(schema):
    """Point local refs (#/components/...) of a sub-schema at the whole specification."""
    if isinstance(schema, dict):
        return {k: ("spec" + v if k == "$ref" and isinstance(v, str) and v.startswith("#") else _anchor(v))
                for k, v in schema.items()}
    if isinstance(schema, list):
        return [_anchor(x) for x in schema]
    return schema


def _walk(node, parts, create=False):
    """The container that holds the last part of a dotted path."""
    for part in parts[:-1]:
        if isinstance(node, list):
            node = node[int(part)]
        elif part in node or not create:
            node = node[part]
        else:
            node = node.setdefault(part, {})
    return node


def _edit_body(body, from_path, keep, unset, sets, field_types=lambda parts: set()):
    """--from, then --keep, then --unset, then --set: edit a body file that is already on this computer, so a
    large body is not sent through the chat again."""
    if from_path:
        if body is None:
            raise ValueError("--from needs --body")
        for part in from_path.split("."):
            body = body[int(part)] if isinstance(body, list) else body[part]
    if keep:
        names = [k.strip() for k in keep.split(",") if k.strip()]
        body = {k: body[k] for k in names if k in (body or {})}
    for path in unset:
        parts = path.split(".")
        node = _walk(body, parts)
        if isinstance(node, list):
            del node[int(parts[-1])]
        else:
            node.pop(parts[-1], None)
    for item in sets:
        path, sep, raw = item.partition("=")
        if not sep:
            raise ValueError(f"--set {item}: needs PATH=VALUE")
        if raw.startswith("@"):
            value = Path(raw[1:]).read_text()
        else:
            try:
                value = json.loads(raw)
            except ValueError:
                value = raw
        parts = path.split(".")
        if isinstance(value, (int, float, bool)) and field_types(parts) & {"string"} \
                and not field_types(parts) & {"integer", "number", "boolean"}:
            value = raw
        if body is None:
            body = {}
        node = _walk(body, parts, create=True)
        if isinstance(node, list):
            node[int(parts[-1])] = value
        else:
            node[parts[-1]] = value
    return body


QUIET_EVENTS = {"tts_delta", "recognition_interim"}


def _watch(c, comm_id, seconds, after):
    """One batch of live call events: one line per event (the noisy kinds are only counted), the last seq, and
    whether the call ended. All events of the batch go to one file of the work folder."""
    import live
    op = "StreamCommunicationEvents"
    method, path, _ = c.ops[op]
    c.guard(method, op)
    url_path = path.replace("{id}", urllib.parse.quote(comm_id, safe=""))
    events, end = live.watch(c.profile_name, c.profile, url_path, seconds, after)
    quiet = {}
    for ev in events:
        if ev.get("type") in QUIET_EVENTS:
            quiet[ev["type"]] = quiet.get(ev["type"], 0) + 1
            continue
        payload = json.dumps(ev.get("payload"), ensure_ascii=False) if ev.get("payload") is not None else ""
        brick = f"{ev.get('brick_type', '')}:{ev.get('brick_id', '')}" if ev.get("brick_id") else ""
        print(f"{ev.get('seq')}  {ev.get('timestamp', '')}  {ev.get('type')}  {brick}  {payload[:160]}".rstrip())
    if quiet:
        print("also: " + ", ".join(f"{k} ×{n}" for k, n in sorted(quiet.items())))
    last = events[-1].get("seq") if events else after
    state = {"ended": "the call ended: the stream closed normally",
             "deadline": f"still running after {seconds} s: call watch again with --after {last}" if last >= 0 else
                         f"nothing to stream after {seconds} s: the call has not started to dial, or the id is wrong "
                         "(check it with GetCommunication)"}.get(end, end)
    print(f"events: {len(events)} · last seq: {last} · {state}")
    if c.work and events:
        c._finish(op, method, url_path, None, 101, {"after": after, "end": end, "events": events})
        print(f"saved: {_home_rel(c.last_log)}", file=sys.stderr)


def cli(scope, argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog=f"{'account' if scope == 'a' else 'tenant'}_api.py",
                                 description=f"Call the AIVA {'Account' if scope == 'a' else 'Tenant'} API "
                                             "by operation id, checked against the specification first.")
    ap.add_argument("--profile")
    ap.add_argument("--account-sid", help="the account a tenant or partner key acts in, for this call only")
    ap.add_argument("--work", default=os.environ.get("AIVA_WORK") or str(Path.home() / ".aiva" / "work" / "calls"),
                    help="work folder of the resource (~/.aiva/work/<type>/<sid>; default ~/.aiva/work/calls): "
                         "every sent request and its whole answer is saved there")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("ops", help="find operations by id, path or summary"); p.add_argument("text", nargs="?", default="")
    p = sub.add_parser("schema", help="one schema of the specification by name, $ref resolved (a brick: Constructor<Type>V1Properties)")
    p.add_argument("name")
    p.add_argument("--depth", type=int, default=2, help="how many levels of $ref to resolve (default 2)")
    p = sub.add_parser("schema-grep", help="schemas whose name, field names or descriptions hold the text")
    p.add_argument("text")
    p = sub.add_parser("show", help="method, path, parameters and body schema of one operation, $ref resolved")
    p.add_argument("operation")
    p.add_argument("--depth", type=int, default=4, help="how many levels of $ref to resolve (default 4)")
    if scope == "a":
        p = sub.add_parser("watch", help="read the live events of a call (StreamCommunicationEvents) for up to --for "
                                         "seconds, or until the call ends; print them in one batch")
        p.add_argument("id", help="the communication id")
        p.add_argument("--for", dest="seconds", type=int, default=60, help="seconds to read before returning (default 60)")
        p.add_argument("--after", type=int, default=-1, help="skip events with seq up to this one (the last seq of the "
                                                             "previous batch)")
    for name in ("check", "call"):
        p = sub.add_parser(name, help="check only" if name == "check" else "check, then send")
        p.add_argument("operation")
        p.add_argument("-p", "--path", action="append", default=[], metavar="NAME=VALUE")
        p.add_argument("-q", "--query", action="append", default=[], metavar="NAME=VALUE")
        p.add_argument("--body", metavar="FILE", help="JSON body; - reads stdin. May be a saved answer file (see --from)")
        p.add_argument("--from", dest="from_path", metavar="PATH",
                       help="take the body from this dotted path of the --body file, for example request.body of a "
                            "saved answer (resend it) or response.snapshot")
        p.add_argument("--keep", metavar="A,B,…", help="keep only these top-level fields of the body")
        p.add_argument("--unset", action="append", default=[], metavar="PATH", help="remove a field (dotted path)")
        p.add_argument("--set", action="append", default=[], metavar="PATH=VALUE",
                       help="set a field (dotted path, list items by number). VALUE is JSON when it parses, else a "
                            "string; a field the schema types as a string keeps digits as a string; @FILE puts the "
                            "text of the file (for example the code of an Edge Function)")
        p.add_argument("--out", metavar="FILE", help="write an answer that is not JSON (audio, CSV) to this file; "
                       "without it, such an answer goes to the work folder next to the request record")
        p.add_argument("--form", action="append", default=[], metavar="NAME=VALUE", help="multipart text part")
        p.add_argument("--file", action="append", default=[], metavar="NAME=PATH", help="multipart file part")
        p.add_argument("--fields", metavar="A,B,…", help="print only these top-level fields (of every row of a list); shorten a long list first with a server filter in -q, such as lang=")
        p.add_argument("--unique", action="store_true", help="with --fields, drop rows that repeat")
        p.add_argument("--print", action="store_true", help="print the whole answer even when it is long")
    a = ap.parse_args(_globals_first(list(sys.argv[1:] if argv is None else argv)))
    try:
        for p in [a.work, getattr(a, "body", None) if getattr(a, "body", None) != "-" else None, getattr(a, "out", None),
                  *[v.split("=", 1)[1] for v in getattr(a, "file", []) if "=" in v],
                  *[v.split("=", 1)[1][1:] for v in getattr(a, "set", []) if "=@" in v]]:
            if p:
                outside_keys(p)
    except RequestRefused as e:
        sys.exit(f"not sent: {e}")
    c = Client(scope, a.profile, a.work)
    if a.account_sid:
        c.profile["account_sid"] = a.account_sid
    if a.cmd == "ops":
        for oid, m, p, s in c.find(a.text):
            print(f"{oid:40} {m:6} {p}  {s}")
        return
    if a.cmd == "watch":
        return _watch(c, a.id, a.seconds, a.after)
    schemas = (c.spec.get("components") or {}).get("schemas") or {}
    if a.cmd == "schema":
        name = next((n for n in schemas if n == a.name), None) or next((n for n in schemas if n.lower() == a.name.lower()), None)
        if not name:
            near = [n for n in schemas if a.name.lower() in n.lower()][:20]
            sys.exit(f"no schema {a.name} in API {c.version}" + (f"; close: {', '.join(near)}" if near else
                     "; search with  schema-grep <text>"))
        print(f"{name}  (API {c.version})")
        print(json.dumps(c.expand(schemas[name], a.depth), ensure_ascii=False, indent=1)[:60000])
        return
    if a.cmd == "schema-grep":
        want = a.text.lower()
        n = 0
        for name, s in schemas.items():
            if want in name.lower():
                print(f"{name}")
                n += 1
            for prop, ps in ((s or {}).get("properties") or {}).items():
                desc = (ps or {}).get("description") or ""
                if want in prop.lower() or want in desc.lower():
                    enum = (ps or {}).get("enum")
                    print(f"{name}.{prop}" + (f"  enum {enum}" if enum else "") + (f"  {' '.join(desc.split())[:160]}" if desc else ""))
                    n += 1
        print(f"\n{n} matches for {a.text!r}; read one with  schema <Name>" if n else f"nothing holds {a.text!r}")
        return
    if a.cmd == "show":
        if a.operation not in c.ops:
            sys.exit(f"no operation {a.operation} in API {c.version}")
        m, p, op = c.ops[a.operation]
        print(f"{m} {p}\n{op.get('summary', '')}\n")
        if op.get("description"):
            print(op["description"].strip() + "\n")
        tags = {t["name"]: t.get("description") for t in c.spec.get("tags") or []}
        for tag in op.get("tags") or []:
            if tags.get(tag):
                print(f"tag {tag}: {tags[tag].strip()}\n")
        for prm in c.params(a.operation):
            print(f"param {prm.get('in')} {prm.get('name')}{' (required)' if prm.get('required') else ''}: "
                  f"{json.dumps(c.expand(prm.get('schema'), 1), ensure_ascii=False)}  {(prm.get('description') or '').strip()}")
        for kind in ("application/json", "multipart/form-data"):
            schema = ((c._resolve(op.get("requestBody")) or {}).get("content") or {}).get(kind, {}).get("schema")
            if schema:
                print(f"\n{'body' if kind == 'application/json' else 'multipart'}:")
                print(json.dumps(c.expand(schema, a.depth), ensure_ascii=False, indent=1)[:40000])
        return
    kv = lambda items: dict(i.split("=", 1) for i in items)
    body = None
    if a.body:
        body = json.load(sys.stdin if a.body == "-" else open(a.body))
    try:
        body = _edit_body(body, a.from_path, a.keep, a.unset, a.set,
                          lambda parts: c.body_field_types(a.operation, parts))
    except (KeyError, IndexError, ValueError, TypeError, OSError) as e:
        sys.exit(f"not sent: body edit: {e}")
    form, files = kv(a.form), kv(a.file)
    multi = bool(form or files)
    try:
        if a.cmd == "check":
            c.check(a.operation, kv(a.path), body, {**form, **files} if multi else None, kv(a.query))
            print(f"ok: {a.operation} matches API {c.version}")
            return
        c.out = getattr(a, "out", None)
        status, resp = c.call(a.operation, kv(a.path), kv(a.query), body,
                              form if multi else None, files if multi else None)
    except RequestRefused as e:
        sys.exit(f"not sent: {e}")
    saved = getattr(c, "last_log", None)
    where = _home_rel(saved) if saved else None
    if a.fields and status < 400:
        names = [f.strip() for f in a.fields.split(",") if f.strip()]
        rows = _rows(resp) if _rows(resp) is not None else [resp]
        absent = [n for n in names if not any(isinstance(r, dict) and n in r for r in rows)]
        if absent and any(isinstance(r, dict) for r in rows):
            first = next(r for r in rows if isinstance(r, dict))
            print(f"note: --fields {', '.join(absent)}: no such field in the answer; fields: {', '.join(first)}",
                  file=sys.stderr)
        resp = _pick(resp, names, a.unique)
    text = json.dumps(resp, ensure_ascii=False, indent=2)
    print(status)
    if a.print or len(text) <= PRINT_LIMIT:
        print(text)
    else:
        print(_summary(resp, len(text)))
    if where:
        print(f"saved: {where}" + ("" if a.print or len(text) <= PRINT_LIMIT else
              f"  (read parts:  home.py json {where} response.<path> [--fields a,b])"), file=sys.stderr)
    if getattr(c, "last_file", None):
        bf = c.last_file
        print(f"body file: {_home_rel(bf['file'])} ({bf['content_type']}, {bf['bytes']} bytes); "
              "open it on the Mac with the MCP tool open_file, or tell the user the path", file=sys.stderr)
    if status >= 400:
        sys.exit(1)
