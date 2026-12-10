"""The skill guides: `home.py guide …`.

The docs portal serves the guides of this skill under /skill/aiva-v3-api/: an index.json with the
size and sha256 of each file, the API version the guides were checked against (`guides_api`) and the
lowest plugin version that reads them (`min_plugin`), and the plugin version this portal build carries (`latest_plugin`). This module keeps a copy under
$HOME/.aiva/cache/<host>/guides/ and checks the index at most every 4 hours, at once when the API version or the plugin version
changes, and on every call while it has no complete copy. It downloads only a file whose size or sha256 changed, and replaces the copy only
when every file downloaded and matched the index, so the cache is always one complete version.

The plugin carries no copy of the guides. A guide is read from the cache while it is complete and this
plugin is not older than `min_plugin`. With no usable cache, the guide command says so and stops.
"""
import hashlib, json, os, re, sys, time, urllib.error, urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILL = "aiva-v3-api"
CHECK_SECONDS = 4 * 3600


def vkey(v):
    return tuple(int(x) for x in re.findall(r"\d+", str(v or "0"))[:3])


def plugin_version():
    f = HERE.parents[1] / ".claude-plugin" / "plugin.json"
    return json.loads(f.read_text()).get("version", "0") if f.exists() else "0"


def chat_mark(home):
    """The file that records that this chat read the SKILL.md of the installed version. A chat is its
    MCP server process: a server older than 0.0.5 sets no AIVA_SERVER_PID, but it is the parent of the script."""
    chat = os.environ.get("AIVA_SERVER_PID") or str(os.getppid())
    return home / "cache" / "skill-read" / f"{chat}-{plugin_version()}"


def chat_note(home):
    """A line for a chat that started with an older plugin: the app updated the files in place, but it
    keeps the SKILL.md text it loaded at the start of the chat. A server older than 0.0.5 passes no
    AIVA_CHAT_PLUGIN; only such a server runs scripts of this version without it."""
    if os.environ.get("AIVA_MCP") != "1":
        return None
    started = os.environ.get("AIVA_CHAT_PLUGIN") or "0.0.4 or older"
    if vkey(plugin_version()) <= vkey(started) or chat_mark(home).exists():
        return None
    return (f"instructions update: aiva {plugin_version()} is installed, this chat started with {started}. "
            "Run home.py skill now, read its output whole, and follow it in place of the aiva-api SKILL.md "
            "loaded at the start of this chat. No new chat is needed.")


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def newer_plugin(home):
    """A line that names a newer plugin version, read from the cached guide indexes, or None."""
    latest = None
    for f in (home / "cache").glob("*/guides/index.json"):
        try:
            v = json.loads(f.read_text()).get("latest_plugin")
        except (OSError, ValueError, AttributeError):
            continue
        if v and vkey(v) > vkey(latest):
            latest = v
    if latest and vkey(latest) > vkey(plugin_version()):
        return (f"plugin update: aiva {latest} is out, this is {plugin_version()}. "
                "Tell the user and give the steps of SKILL.md, *Update*.")
    return None


class Guides:
    def __init__(self, home, host, docs_base):
        self.url = f"{docs_base.rstrip('/')}/skill/{SKILL}"
        self.dir = home / "cache" / host / "guides"

    def cached_index(self):
        f = self.dir / "index.json"
        try:
            return json.loads(f.read_text()) if f.exists() else None
        except ValueError:
            return None

    def portal_usable(self):
        """The portal copy is read when it is complete and this plugin can read its format."""
        idx = self.cached_index()
        if not idx or vkey(plugin_version()) < vkey(idx.get("min_plugin")):
            return None
        for name, meta in idx.get("files", {}).items():
            f = self.dir / name
            if not f.exists() or sha256(f.read_bytes()) != meta["sha256"]:
                return None
        return idx

    def sync(self, force=False):
        """Fetch the index and the changed files; return a line that says what happened."""
        stamp = self.dir / "checked"
        if (not force and stamp.exists() and time.time() - stamp.stat().st_mtime < CHECK_SECONDS
                and stamp.read_text().strip() == plugin_version() and self.portal_usable()):
            return None
        try:
            idx = json.loads(urllib.request.urlopen(f"{self.url}/index.json", timeout=30).read())
            files = idx["files"]
            for meta in files.values():
                int(meta["size"]), str(meta["sha256"]), str(meta["path"])
        except urllib.error.HTTPError as e:
            self.dir.mkdir(parents=True, exist_ok=True)
            stamp.write_text(plugin_version())
            return f"guides: the portal has no guides of this skill ({e.code}); {self.kept()}"
        except (urllib.error.URLError, OSError, ValueError, KeyError, TypeError, AttributeError) as e:
            return f"guides: not checked ({e}); {self.kept()}"
        if vkey(plugin_version()) < vkey(idx.get("min_plugin")):
            return (f"guides: the portal guides need plugin {idx['min_plugin']} or newer; this plugin is "
                    f"{plugin_version()}. Tell the user to update the plugin as SKILL.md, *Update*, says. {self.kept()}")
        self.dir.mkdir(parents=True, exist_ok=True)
        new, bad = [], []
        for name, meta in files.items():
            f = self.dir / name
            if any(".." in Path(p).parts or Path(p).is_absolute() for p in (name, meta["path"])):
                bad.append(f"{name} (not a relative path)")
                continue
            if f.exists() and f.stat().st_size == meta["size"] and sha256(f.read_bytes()) == meta["sha256"]:
                continue
            try:
                data = urllib.request.urlopen(f"{self.url}/{meta['path']}", timeout=30).read()
            except (urllib.error.URLError, OSError) as e:
                bad.append(f"{name} ({e})")
                continue
            if len(data) != meta["size"] or sha256(data) != meta["sha256"]:
                bad.append(f"{name} (does not match index.json)")
                continue
            f.parent.mkdir(parents=True, exist_ok=True)
            tmp = f.with_name(f.name + ".new")
            tmp.write_bytes(data)
            new.append((tmp, f))
        if bad:
            for tmp, _ in new:
                tmp.unlink()
            return f"guides: failed: {', '.join(bad)}; {self.kept()}"
        for tmp, f in new:
            tmp.replace(f)
        changed = [str(f.relative_to(self.dir)) for _, f in new]
        tmp = self.dir / "index.json.new"
        tmp.write_text(json.dumps(idx, indent=1) + "\n")
        tmp.replace(self.dir / "index.json")
        stamp.write_text(plugin_version())
        return f"guides: {'updated ' + ', '.join(changed) if changed else 'current'} (API {idx.get('guides_api')})"

    def kept(self):
        return "the cached copy is read" if self.portal_usable() else "no guides are available"

    def source(self):
        """(where the guides come from, the API version they were checked against, a path for a name),
        or None when there is no usable cached copy."""
        idx = self.portal_usable()
        if not idx:
            return None
        return f"portal {self.url}", idx.get("guides_api"), lambda n: self.dir / n

    def names(self):
        return list((self.portal_usable() or {}).get("files") or [])

    def need(self):
        """The source, or exit with what to do when the guides are not available."""
        src = self.source()
        if not src:
            sys.exit(f"the skill guides are not available: {self.url}/index.json did not give a usable copy "
                     "(see the line above). Every guide command and the reconcile try again by themselves. Until "
                     "the portal answers, read it by page: home.py docs find <words>.")
        return src

    def resolve(self, name):
        names = self.names()
        hits = [n for n in names if n == name or Path(n).stem == name.removesuffix(".md")]
        if len(hits) != 1:
            sys.exit(f"no guide {name!r}; guides: {', '.join(names)}")
        return hits[0]


REF_PAGE = re.compile(r"`(?:docs (?:read )?|home\.py docs read )?([a-z0-9-]+~[a-z0-9~-]+(?:#[a-z0-9-]+)?)")
REF_SHOW = re.compile(r"`show ([A-Za-z0-9]+)`")
REF_SCHEMA = re.compile(r"`schema ([A-Z][A-Za-z0-9]+)")
REF_NAME = re.compile(r"`([A-Z][a-z]+[A-Z][A-Za-z0-9]+)`")


def check(g, ops, schemas, pages, skip=()):
    """Each reference of the guides in use that does not resolve: an operation or a schema the cached
    specification lacks, a page or a section the portal copy lacks. ops is a set of operation ids,
    pages maps a page slug to its section anchors; an empty argument skips that kind. The docs build
    runs the same check against its pinned specification; this one runs against the running API."""
    _, _, path = g.need()
    out = []
    for name in g.names():
        if name.startswith(tuple(skip)):
            continue
        for n, line in enumerate(path(name).read_text().split("\n"), 1):
            at = f"{name}:{n}"
            if pages:
                for ref in REF_PAGE.findall(line):
                    page, _, sec = ref.partition("#")
                    if page.endswith("~"):
                        continue
                    if page not in pages and "guides~" + page in pages:
                        page = "guides~" + page
                    if page not in pages:
                        out.append(f"{at}: no portal page {page}")
                    elif sec and sec not in pages[page]:
                        out.append(f"{at}: no section #{sec} in {page}")
            if ops:
                for op in REF_SHOW.findall(line):
                    if op not in ops:
                        out.append(f"{at}: no operation {op} in the running specification")
                for sc in REF_SCHEMA.findall(line):
                    if schemas and sc not in schemas:
                        out.append(f"{at}: no schema {sc} in the running specification")
                for nm in REF_NAME.findall(line):
                    if nm not in ops and (not schemas or nm not in schemas):
                        out.append(f"{at}: `{nm}` is neither an operation nor a schema of the running specification")
    return out


def named_operations(g, ops):
    """{operation id: [file:line, …]} for every operation the guides in use name."""
    _, _, path = g.need()
    out = {}
    for name in g.names():
        for n, line in enumerate(path(name).read_text().split("\n"), 1):
            for nm in set(REF_NAME.findall(line)) | set(REF_SHOW.findall(line)):
                if nm in ops:
                    out.setdefault(nm, []).append(f"{name}:{n}")
    return out


def cmd(a, home, host, docs_base):
    g = Guides(home, host, docs_base)
    note = g.sync(force=a.name == "sync")
    if note:
        print(note, file=sys.stderr if a.name not in (None, "sync") else sys.stdout)
    if newer := newer_plugin(home):
        print(newer, file=sys.stderr)
    where, api, path = g.need()
    if a.name in (None, "sync"):
        print(f"source: {where}; checked against API {api}")
        for n in g.names():
            print(f"  {n}  ({path(n).stat().st_size} bytes)  read: home.py guide {Path(n).stem}")
        return
    name = g.resolve(a.name)
    print(f"source: {where} · {name} · checked against API {api}\n")
    sys.stdout.write(path(name).read_text())


def guides_api(home, host, docs_base):
    src = Guides(home, host, docs_base).source()
    return src[1] if src else None
