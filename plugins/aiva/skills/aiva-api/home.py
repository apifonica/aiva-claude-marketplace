#!/usr/bin/env python3
"""The skill home $HOME/.aiva: the API changelog and the local files. Needs no API key.

In a session whose shell cannot see $HOME/.aiva or has no network (the Claude desktop app, a cloud
session), the MCP tools `run_read` and `run_write` start this script on the computer that holds the skill home.

  home.py changelog [--since VERSION]   running API version, the sections after the last saved fetch,
                                        and the helpers whose operations changed since they were written
  home.py ls [PATH]                     files under $HOME/.aiva (or under PATH inside it)
  home.py grep TEXT [PATH]              saved files under work/ (or PATH) that contain TEXT, newest first
  home.py cat PATH                      print one file
  home.py json PATH [KEY.KEY.0…] [--fields a,b]   print one part of a JSON file (a saved answer)
  home.py write PATH [--append]         write stdin to one file (lessons.md, helpers/…, work/…)
  home.py docs toc [PAGE]               the docs portal: every page with its size, or the sections of one page
  home.py docs find WORDS [--api]       sections (and with --api operations) that contain all the words
  home.py docs read PAGE[#ANCHOR]       one page or one section of it, with its URL
  home.py docs op OPERATIONID           one operation of the portal's API reference
  home.py docs images PAGE [N]          the images of a page with their captions; N loads one
  home.py docs refresh                  fetch the portal copy again
  home.py docs raw PATH                 one portal file as it is (llms.txt, llms-api.txt, a page's index.md)
  home.py guide [NAME]                  the skill guides (map, scenario, agent, diagnose, sms, results, tenant), downloaded
                                        from the docs portal and cached; NAME prints one. Checked every 4 hours
  home.py guide sync                    check the portal for a new version of the guides now
  home.py guide check                   every reference of the guides against the running specification
                                        and the portal copy
  home.py skill                         the SKILL.md of the installed plugin, for a chat that started before an update
  home.py lessons [WORDS] [--all]       the active lessons (or all), those that name WORDS or an operation
  home.py lessons add --rule TEXT [--op A,B] [--symptom TEXT] [--source REF]   add one lesson in the fixed form
  home.py lessons compacted             record that the lessons were compacted today

PATH is relative to $HOME/.aiva and stays inside it. config.json and venv/ are not written here.
"""
import argparse, json, os, re, sys, time, urllib.error, urllib.parse, urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import auth  # noqa: E402
import guides  # noqa: E402
import portal  # noqa: E402

HOME = Path.home() / ".aiva"
PROTECTED = ("config.json", "venv")


def inside(rel):
    p = (HOME / (rel or ".")).resolve()
    if p != HOME.resolve() and HOME.resolve() not in p.parents:
        sys.exit(f"{rel}: outside {HOME}")
    return p


def vkey(v):
    return tuple(int(x) for x in re.findall(r"\d+", v)[:3])


def sections(text):
    """[(version, text)] in the order of the file, newest first."""
    parts = re.split(r"(?m)^## ", text)
    return [(s.split("\n", 1)[0].strip(), "## " + s.rstrip()) for s in parts[1:]]


def api_base():
    """The API base and the docs portal of the selected profile; the cloud ones without a profile."""
    try:
        _, p = auth.resolve(None)
        base = p.get("base", auth.DEFAULT_BASE).rstrip("/")
        return base, p.get("docs")
    except SystemExit:
        return auth.DEFAULT_BASE.rstrip("/"), None


def cmd_docs(a):
    base, docs = api_base()
    portal.cmd(a, HOME, urllib.parse.urlparse(base).netloc, docs)


def cmd_guide(a):
    base, docs = api_base()
    host = urllib.parse.urlparse(base).netloc
    if a.name == "check":
        review_guides(HOME / "cache" / host, [], None, host, docs)
        return
    guides.cmd(a, HOME, host, docs or portal.DEFAULT_DOCS)


def cmd_changelog(a):
    base, docs = api_base()
    cache = HOME / "cache" / urllib.parse.urlparse(base).netloc
    cache.mkdir(parents=True, exist_ok=True)
    try:
        text = urllib.request.urlopen(f"{base}/v1/changelog.md", timeout=60).read().decode()
    except urllib.error.URLError as e:
        sys.exit(f"cannot read {base}/v1/changelog.md ({e}): the reconcile stops here")
    secs = sections(text)
    if not secs:
        sys.exit("the changelog has no version sections")
    running = secs[0][0]
    saved = sorted((f.stem.removeprefix("changelog-") for f in cache.glob("changelog-*.md")), key=vkey)
    host = urllib.parse.urlparse(base).netloc
    since = a.since or (saved[-1] if saved else guides.guides_api(HOME, host, docs or portal.DEFAULT_DOCS)) or running
    (cache / f"changelog-{running}.md").write_text(text)
    new = [s for v, s in secs if vkey(v) > vkey(since)]
    print(f"running API: {running} ({base})")
    print(f"compared with: {since} ({'last saved fetch' if saved and not a.since else 'the API version of the guides' if not a.since else 'asked'})")
    print(f"new sections: {len(new)}")
    for s in new:
        print("\n" + s)
    if refresh_specs(base, cache, running):
        portal.Docs(HOME, host, docs).index(refresh=True)
        print(guides.Guides(HOME, host, docs or portal.DEFAULT_DOCS).sync(force=True))
    review_helpers(cache, secs, running)
    review_lessons(cache, secs, since)
    review_guides(cache, secs, since, host, docs)


LESSONS = HOME / "lessons.md"
LESSON = re.compile(r"(?ms)^## (L\d+) (.*?)(?=^## L\d+ |\Z)")
COMPACT_DAYS = 7


def lessons_meta():
    f = HOME / "lessons.meta.json"
    return json.loads(f.read_text()) if f.exists() else {}


def lesson_list():
    text = LESSONS.read_text() if LESSONS.exists() else ""
    out = []
    for lid, body in LESSON.findall(text):
        status = (re.search(r"status: (\w+)", body) or [None, "active"])[1]
        ops = (re.search(r"operations: ([^·\n]*)", body) or [None, ""])[1]
        out.append({"id": lid, "text": "## " + lid + " " + body.rstrip(), "status": status,
                    "ops": [o.strip() for o in ops.split(",") if o.strip() and o.strip() != "-"]})
    return out


def cmd_lessons(a):
    a.lessons_cmd = a.words[0] if a.words[:1] in (["add"], ["compacted"]) else "list"
    if a.lessons_cmd == "add" and not a.rule:
        sys.exit("lessons add needs --rule TEXT")
    if a.lessons_cmd == "compacted":
        meta = lessons_meta()
        meta["compacted"] = time.strftime("%Y-%m-%d")
        (HOME / "lessons.meta.json").write_text(json.dumps(meta) + "\n")
        print(f"lessons compacted on {meta['compacted']}")
        return
    if a.lessons_cmd == "add":
        items = lesson_list()
        n = max([int(x["id"][1:]) for x in items] or [0]) + 1
        cache = sorted((HOME / "cache").glob("*/changelog-*.md"), key=lambda f: vkey(f.stem))
        api = cache[-1].stem.removeprefix("changelog-") if cache else "?"
        title = a.rule.split(". ")[0][:80]
        entry = (f"\n## L{n} {title}\n- date: {time.strftime('%Y-%m-%d')} · api: {api} · operations: {a.op or '-'} · status: active\n"
                 + (f"- symptom: {a.symptom}\n" if a.symptom else "") + f"- rule: {a.rule}\n"
                 + f"- source: {a.source or 'none: not in the portal or the specification'}\n")
        with open(LESSONS, "a") as out:
            out.write(entry)
        print(f"added L{n} to lessons.md")
        return
    items = lesson_list()
    words = [w.lower() for w in (a.words or [])]
    shown = [x for x in items if (a.all or x["status"] == "active") and all(w in x["text"].lower() for w in words)]
    for x in shown:
        print(x["text"] + "\n")
    active = sum(x["status"] == "active" for x in items)
    print(f"{len(shown)} shown; {active} active of {len(items)} lessons" if items else "no lessons yet")
    due = compaction_due(items)
    if due:
        print(due)


def compaction_due(items):
    if sum(x["status"] == "active" for x in items) < 2:
        return ""
    last = lessons_meta().get("compacted")
    dates = [d for x in items for d in re.findall(r"date: (\d{4}-\d\d-\d\d)", x["text"])]
    start = last or (min(dates) if dates else time.strftime("%Y-%m-%d"))
    days = (time.time() - time.mktime(time.strptime(start, "%Y-%m-%d"))) / 86400
    if days < COMPACT_DAYS:
        return ""
    return (f"lessons: {'last compacted' if last else 'the oldest lesson is'} {int(days)} days ago; compact them now "
            "(SKILL.md, Lessons), then  home.py lessons compacted")


ROUTE = re.compile(r"`(GET|POST|PUT|PATCH|DELETE) (/v1/[^`\s]+)`")
HELPER_API = re.compile(r"(?m)^# aiva-api: (\S+)")


def spec_index(cache):
    """(operation id -> "METHOD path", schema names) of both specifications; empty without PyYAML."""
    try:
        import yaml
    except ImportError:
        return {}, set()
    ops, schemas = {}, set()
    for scope in ("a", "t"):
        f = cache / f"openapi-{scope}.yaml"
        if f.exists():
            doc = yaml.safe_load(f.read_text())
            schemas |= set((doc.get("components") or {}).get("schemas") or {})
            for path, item in (doc.get("paths") or {}).items():
                for method, op in item.items():
                    if isinstance(op, dict) and "operationId" in op:
                        ops[op["operationId"]] = f"{method.upper()} {path}"
    return ops, schemas


def operations(cache):
    return spec_index(cache)[0]


def review_helpers(cache, secs, running):
    """A helper names the API version it was written for in a line '# aiva-api: <version>'. List each
    helper that is older than the running API, with the operations it uses that a newer changelog
    section names."""
    files = sorted({*HOME.glob("helpers/**/*.py"), *HOME.glob("work/**/*.py")})
    if not files:
        return
    ops = operations(cache)
    print("\nhelpers:")
    for f in files:
        text = f.read_text(errors="replace")
        rel = f.relative_to(HOME)
        m = HELPER_API.search(text)
        if not m:
            print(f"  {rel}: no '# aiva-api: <version>' line; check it against the running API {running} and add the line")
            continue
        written = m[1]
        if vkey(written) >= vkey(running):
            print(f"  {rel}: {written}, current")
            continue
        used = {o for o in re.findall(r"\b[A-Z][A-Za-z0-9]+\b", text) if o in ops}
        hits = []
        for v, s in secs:
            if vkey(v) <= vkey(written):
                continue
            routes = {f"{a} {b}" for a, b in ROUTE.findall(s)}
            hits += [f"{o} ({ops[o]}) in {v}" for o in sorted(used) if ops[o] in routes]
        if hits:
            print(f"  {rel}: written for {written}; changed since: " + "; ".join(hits))
        elif ops:
            print(f"  {rel}: written for {written}; no operation it uses changed; set its line to {running}")
        else:
            print(f"  {rel}: written for {written}; operations not compared (no PyYAML); read the sections above")


def review_lessons(cache, secs, since):
    """Each active lesson that names an operation a new changelog section changes, and whether the
    lessons are due for their weekly compaction."""
    items = lesson_list()
    if not items:
        return
    ops = operations(cache)
    flagged = []
    for x in items:
        if x["status"] != "active":
            continue
        for v, s in secs:
            if vkey(v) <= vkey(since):
                continue
            routes = {f"{m} {r}" for m, r in ROUTE.findall(s)}
            flagged += [f"  {x['id']}: {o} ({ops[o]}) changed in {v}" for o in x["ops"] if ops.get(o) in routes]
    active = sum(x["status"] == "active" for x in items)
    print(f"\nlessons: {active} active of {len(items)}" + (" ; check these against the sections above:" if flagged else ""))
    for line in flagged:
        print(line)
    due = compaction_due(items)
    if due:
        print(due)


def key_level():
    try:
        return auth.resolve(None)[1].get("level")
    except SystemExit:
        return None


def review_guides(cache, secs, since, host, docs):
    """The references of the guides that do not resolve against the running specification and the
    portal copy, and the operations the guides name that a new changelog section changes."""
    g = guides.Guides(HOME, host, docs or portal.DEFAULT_DOCS)
    note = g.sync()
    if note:
        print("\n" + note)
    ops, schemas = spec_index(cache)
    idx = portal.Docs(HOME, host, docs).index_file
    pages = {p["slug"]: {x["anchor"] for x in p["sections"]} for p in json.loads(idx.read_text())["pages"]} if idx.exists() else {}
    if not g.source():
        print("\nguides: no usable copy of the portal guides; not checked")
        return
    where, api, _ = g.source()
    account_key = key_level() in ("account", "unknown")
    problems = guides.check(g, set(ops), schemas, pages, skip=("tenant/",) if account_key else ())
    skipped = [k for k, v in (("operations (no cached specification or no PyYAML)", ops), ("portal pages (no portal copy)", pages)) if not v]
    if account_key:
        skipped.append("tenant guides (account key)")
    print(f"\nguides: {where}, checked against API {api}" + (f"; not compared: {', '.join(skipped)}" if skipped else ""))
    for line in problems:
        print(f"  {line}")
    named = guides.named_operations(g, ops)
    changed = []
    for v, s in secs:
        if since and vkey(v) <= vkey(since):
            continue
        routes = {f"{m} {r}" for m, r in ROUTE.findall(s)}
        changed += [f"  {o} ({ops[o]}) changed in {v}; named at {', '.join(at[:3])}" for o, at in sorted(named.items()) if ops[o] in routes]
    for line in changed:
        print(line)
    if problems or changed:
        print("  Follow the specification and the changelog where a guide line differs, and tell the user the guides need an update.")
    elif ops or pages:
        print("  every reference resolves" + ("; no operation they name changed" if secs else ""))


def spec_version(path):
    m = re.search(r"(?m)^info:\n(?:[ \t]+.*\n)*?[ \t]+version:\s*['\"]?([^'\"\s]+)", path.read_text()) if path.exists() else None
    return m[1] if m else None


def refresh_specs(base, cache, running):
    """The Account API specification carries the changelog version; when the cached one is older,
    fetch both specifications again, so the client checks requests against the running API."""
    cached = spec_version(cache / "openapi-a.yaml")
    if cached is None or cached == running:
        return False
    for scope in ("a", "t"):
        try:
            text = urllib.request.urlopen(f"{base}/v1/{scope}/openapi.yaml", timeout=60).read()
        except urllib.error.URLError as e:
            print(f"specification {scope} not refreshed ({e}); the client uses the cached one", file=sys.stderr)
            continue
        (cache / f"openapi-{scope}.yaml").write_bytes(text)
    print(f"specification: cached {cached}, running {running}; fetched again: {spec_version(cache / 'openapi-a.yaml')}")
    return True


def cmd_grep(a):
    root = inside(a.path or "work")
    hits = []
    for f in root.rglob("*.json") if root.is_dir() else [root]:
        n = f.read_text(errors="replace").count(a.text)
        if n:
            hits.append((f.stat().st_mtime, f, n))
    for _, f, n in sorted(hits, reverse=True)[:50]:
        print(f"{f.relative_to(HOME.resolve())}  {n}")
    if not hits:
        print(f"no saved file contains {a.text!r}")


def cmd_ls(a):
    root = inside(a.path)
    if root.is_file():
        print(root.relative_to(HOME.resolve()))
        return
    depth = len(root.relative_to(HOME.resolve()).parts)
    for f in sorted(root.rglob("*")):
        rel = f.relative_to(HOME.resolve())
        if rel.parts[0] == "venv" and len(rel.parts) > 2 or \
                rel.parts[0] == "cache" and len(rel.parts) > max(depth + 1, 3):
            continue
        print(f"{rel}{'/' if f.is_dir() else ''}  {f.stat().st_size if f.is_file() else ''}".rstrip())


def cmd_cat(a):
    f = inside(a.path)
    if not f.is_file():
        sys.exit(f"{a.path}: no such file in {HOME}")
    sys.stdout.write(f.read_text())


def cmd_json(a):
    f = inside(a.file)
    if not f.is_file():
        sys.exit(f"{a.file}: no such file in {HOME}")
    node = json.loads(f.read_text())
    for part in [x for x in (a.path or "").split(".") if x]:
        try:
            node = node[int(part)] if isinstance(node, list) else node[part]
        except (KeyError, IndexError, ValueError, TypeError):
            keys = list(node)[:50] if isinstance(node, dict) else f"a list of {len(node)}" if isinstance(node, list) else type(node).__name__
            sys.exit(f"no {part!r} at this level; it holds: {keys}")
    if a.fields:
        names = [x.strip() for x in a.fields.split(",") if x.strip()]
        keep = lambda o: {k: o[k] for k in names if k in o} if isinstance(o, dict) else o
        node = [keep(x) for x in node] if isinstance(node, list) else keep(node)
    print(json.dumps(node, ensure_ascii=False, indent=2))


ERROR_KEYS = ("message", "error", "detail", "title", "code")


def answer_error(resp):
    """A short error text of a saved answer: its error fields, never its data."""
    if isinstance(resp, dict):
        parts = [f"{k}: {resp[k]}" for k in ERROR_KEYS if isinstance(resp.get(k), (str, int))]
        return "; ".join(parts)[:300]
    return ""


def cmd_report(a):
    """A bug report for the plugin authors: versions, the key level, and the recent requests with status and
    error text. No key, no email, no account names, no request or answer bodies."""
    cfg = auth.load()
    name = os.environ.get("AIVA_PROFILE") or cfg.get("profile")
    prof = cfg["profiles"].get(name, {})
    host = urllib.parse.urlparse(prof.get("base", auth.DEFAULT_BASE)).hostname or "?"
    idx = guides.Guides(HOME, host, "").cached_index() or {}
    logs = sorted((HOME / "work").rglob("[0-9][0-9][0-9]-*.json"), key=lambda f: f.stat().st_mtime)[-a.last:]
    api, failed, ok = "?", [], {}
    for f in logs:
        try:
            rec = json.loads(f.read_text())
        except (ValueError, OSError):
            continue
        api = rec.get("api", api)
        op, method, status = rec.get("operation", "?"), (rec.get("request") or {}).get("method", "?"), rec.get("status", "?")
        if isinstance(status, int) and status < 400:
            ok[op] = ok.get(op, 0) + 1
            continue
        key = (op, method, status, answer_error(rec.get("response")).replace("|", "/"))
        if failed and failed[-1][0] == key:
            failed[-1][2], failed[-1][3] = rec.get("time", "?"), failed[-1][3] + 1
        else:
            failed.append([key, rec.get("time", "?"), rec.get("time", "?"), 1])
    rows = [f"| {t1}{'' if n == 1 else ' … ' + t2} | `{op}` | {m} | {st} | {n} | {err} |"
            for (op, m, st, err), t1, t2, n in failed]
    total = sum(ok.values()) + sum(x[3] for x in failed)
    week = time.strftime("%Y-%m-%d", time.localtime(time.time() - 7 * 86400))
    lessons = []
    for x in lesson_list():
        date = (re.search(r"date: (\S+)", x["text"]) or [None, ""])[1]
        rule = (re.search(r"rule: (.*)", x["text"]) or [None, ""])[1]
        if date >= week:
            lessons.append(f"- {x['id']} ({date}): {rule[:200]}")
    out = HOME / "feedback" / time.strftime("%Y-%m-%d-%H%M%S.md")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join([
        "# AIVA plugin feedback", "",
        "## Summary", "", "<to be written: one to three lines, the problem and where it is>", "",
        "## What happened", "", "<to be written: what the user tried, what they expected, where it failed>", "",
        "## Findings", "",
        "### Plugin", "", "<to be written: scripts, MCP tools, install; or none>", "",
        "### Platform", "", "<to be written: API answers and behaviour; or none>", "",
        "### Guide", "", "<to be written: guide or docs page wrong or missing; or none>", "",
        "## Environment", "",
        f"- plugin: {guides.plugin_version()}",
        f"- API host: {host} · API version: {api}",
        f"- guides: API {idx.get('guides_api', '?')} · min plugin {idx.get('min_plugin', '?')}",
        f"- key level: {prof.get('level', 'unknown')}",
        f"- system: {sys.platform} · Python {sys.version.split()[0]} · through MCP: {'yes' if os.environ.get('AIVA_MCP') else 'no'}",
        "", f"## Last {total} requests", "",
        f"Succeeded: {', '.join(f'`{op}` ×{n}' for op, n in sorted(ok.items())) or 'none'}.", "",
        "Failed (repeats in a row are one line):", "",
        *(["| time | operation | method | status | count | error |", "|---|---|---|---|---|---|", *rows] if rows else ["none"]),
        "", "## Lessons added in the last 7 days", "", *(lessons or ["none"]), ""]))
    print(f"wrote {out.relative_to(HOME)}: fill in Summary, What happened and Findings, write the whole file back with home.py write, then show it to the user")


def cmd_skill(a):
    """The SKILL.md of the installed plugin, for a chat that holds the text of an older one."""
    mark = guides.chat_mark(HOME)
    mark.parent.mkdir(parents=True, exist_ok=True)
    mark.touch()
    print(f"aiva {guides.plugin_version()} SKILL.md: it replaces the aiva-api SKILL.md loaded at the start of this chat\n")
    sys.stdout.write((Path(__file__).resolve().parent / "SKILL.md").read_text())


def cmd_write(a):
    f = inside(a.path)
    rel = f.relative_to(HOME.resolve())
    if rel.parts and rel.parts[0].casefold() in PROTECTED:
        sys.exit(f"{a.path}: not written here")
    f.parent.mkdir(parents=True, exist_ok=True)
    data = sys.stdin.read()
    with open(f, "a" if a.append else "w") as out:
        out.write(data)
    print(f"{'appended to' if a.append else 'wrote'} {rel}: {len(data)} characters")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("changelog"); p.add_argument("--since")
    p = sub.add_parser("ls"); p.add_argument("path", nargs="?")
    p = sub.add_parser("grep"); p.add_argument("text"); p.add_argument("path", nargs="?")
    p = sub.add_parser("cat"); p.add_argument("path")
    p = sub.add_parser("json"); p.add_argument("file"); p.add_argument("path", nargs="?"); p.add_argument("--fields")
    p = sub.add_parser("write"); p.add_argument("path"); p.add_argument("--append", action="store_true")
    p = sub.add_parser("docs"); ds = p.add_subparsers(dest="docs_cmd", required=True)
    q = ds.add_parser("toc"); q.add_argument("page", nargs="?")
    q = ds.add_parser("find"); q.add_argument("text", nargs="+"); q.add_argument("--api", action="store_true")
    q = ds.add_parser("read"); q.add_argument("ref")
    q = ds.add_parser("op"); q.add_argument("operation")
    q = ds.add_parser("images"); q.add_argument("page"); q.add_argument("n", nargs="?", type=int)
    ds.add_parser("refresh")
    q = ds.add_parser("raw"); q.add_argument("path")
    p = sub.add_parser("guide"); p.add_argument("name", nargs="?", help="a guide, sync or check")
    sub.add_parser("skill")
    p = sub.add_parser("report"); p.add_argument("--last", type=int, default=30)
    p = sub.add_parser("lessons"); p.add_argument("words", nargs="*"); p.add_argument("--all", action="store_true")
    for o in ("--rule", "--op", "--symptom", "--source"):
        p.add_argument(o)
    a = ap.parse_args()
    if os.environ.get("AIVA_READ_ONLY") and (a.cmd in ("write", "report") or (a.cmd == "lessons" and a.words[:1] in (["add"], ["compacted"]))):
        sys.exit(f"home.py {a.cmd} writes a file: this run is read only (MCP run_read); use run_write")
    HOME.mkdir(exist_ok=True)
    {"changelog": cmd_changelog, "ls": cmd_ls, "grep": cmd_grep, "cat": cmd_cat, "json": cmd_json, "write": cmd_write,
     "docs": cmd_docs, "guide": cmd_guide, "skill": cmd_skill, "lessons": cmd_lessons, "report": cmd_report}[a.cmd](a)


if __name__ == "__main__":
    main()
