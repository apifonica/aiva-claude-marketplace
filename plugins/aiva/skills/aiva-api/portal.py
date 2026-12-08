"""The docs portal as local, addressable pages: `home.py docs …`.

The portal publishes every guide page as markdown (`<page URL>/index.md`) and every API operation in
one file (`llms-api.txt`). This module keeps a copy of both under $HOME/.aiva/cache/<host>/docs/, cut
into pages, sections and operations, so Claude reads exactly the part a task needs:

  pages/<slug>.md      one guide page; <slug> is its URL path with '/' as '~' (guides~build~variables)
  ops/<OperationId>.md one operation of llms-api.txt
  index.json           pages with title, URL, description and sections (anchor, level, lines, tokens)

The copy is fetched again after 24 hours, or when `home.py changelog` finds a new API version.

How the portal is read: from /llms-index.json when its `format` is one this module knows (the portal
build writes it and checks its shape). Without it, from the sitemap and llms-api.txt, cut by the
regular expressions of RULES; $HOME/.aiva/docs-format.json overrides any of them, so a changed portal
layout is fixed by editing data, not code. When neither gives pages and operations, the old copy is
kept, and `home.py docs raw <path>` prints any portal file as it is.
"""
import concurrent.futures, json, re, shutil, subprocess, sys, time, urllib.error, urllib.parse, urllib.request
from pathlib import Path

DEFAULT_DOCS = "https://docs.aiva.apifonica.com"
REFRESH_SECONDS = 24 * 3600
INDEX_FORMATS = (1,)
RULES = {
    "sitemap": "sitemap-0.xml",
    "loc": r"<loc>([^<]+)</loc>",
    "skip": ["/api/account/operations/", "/api/tenant/operations/"],
    "page_markdown": "{path}index.md",
    "op_start": r"^### ",
    "op_id": r"Operation id: `([A-Za-z0-9_]+)`",
    "heading": r"^(#{2,4}) (.+)$",
}


def rules(home):
    """RULES with the overrides of $HOME/.aiva/docs-format.json."""
    f = home / "docs-format.json"
    out = dict(RULES)
    if f.exists():
        try:
            out.update(json.loads(f.read_text()))
        except ValueError as e:
            print(f"docs-format.json ignored ({e})", file=sys.stderr)
    return out


def tokens(text):
    return max(1, len(text) // 4)


def anchor(title):
    """The anchor the portal gives a heading: lower case, punctuation dropped, spaces as '-'."""
    t = re.sub(r"[`*_\[\]()]", "", title.strip().lower())
    t = re.sub(r"[^\w\s-]", "", t)
    return re.sub(r"\s", "-", t)


def slug_of(url_path):
    return url_path.strip("/").replace("/", "~") or "index"


def sections(text, heading=RULES["heading"]):
    """[(anchor, level, title, first line, last line)] of the ## and ### headings, 1-based lines."""
    lines = text.split("\n")
    heads = [(i, len(m[1]), m[2].strip()) for i, l in enumerate(lines)
             if (m := re.match(heading, l))]
    out, seen = [], {}
    for k, (i, level, title) in enumerate(heads):
        end = next((j for j, lv, _ in heads[k + 1:] if lv <= level), len(lines))
        a = anchor(title)
        if a in seen:
            seen[a] += 1
            a = f"{a}-{seen[a]}"
        else:
            seen[a] = 0
        out.append({"anchor": a, "level": level, "title": title, "from": i + 1, "to": end,
                    "tokens": tokens("\n".join(lines[i:end]))})
    return out


def get(url):
    return urllib.request.urlopen(url, timeout=60).read().decode()


def ops_by_lines(api, ranges):
    """{operation id: chunk} cut from llms-api.txt by the line ranges of llms-index.json."""
    lines = api.split("\n")
    return {oid: "\n".join(lines[r["from"] - 1:r["to"]]).rstrip() + "\n" for oid, r in ranges.items()}


def ops_by_rules(api, r):
    out = {}
    for c in re.split(f"(?m)(?={r['op_start']})", api):
        m = re.search(r["op_id"], c)
        if m and re.match(r["op_start"], c):
            out[m[1]] = c.rstrip() + "\n"
    return out


class Docs:
    def __init__(self, home, host, base=None):
        self.home = home
        self.base = (base or DEFAULT_DOCS).rstrip("/")
        self.dir = home / "cache" / host / "docs"
        self.index_file = self.dir / "index.json"

    def index(self, refresh=False):
        fresh = self.index_file.exists() and time.time() - self.index_file.stat().st_mtime < REFRESH_SECONDS
        if refresh or not fresh:
            try:
                self.fetch()
            except (urllib.error.URLError, OSError) as e:
                if not self.index_file.exists():
                    sys.exit(f"cannot read the docs portal {self.base} ({e})")
                print(f"docs not refreshed ({e}); using the cached copy", file=sys.stderr)
        if not self.index_file.exists():
            sys.exit(f"no copy of the docs portal {self.base}; read its files with  home.py docs raw <path>")
        return json.loads(self.index_file.read_text())

    def site_index(self):
        """The portal's /llms-index.json when its format is known, else None."""
        try:
            idx = json.loads(get(f"{self.base}/llms-index.json"))
        except (urllib.error.URLError, OSError, ValueError):
            return None
        if idx.get("format") not in INDEX_FORMATS:
            print(f"docs: llms-index.json has format {idx.get('format')}, this plugin reads {INDEX_FORMATS}; "
                  "the sitemap and the rules are read instead", file=sys.stderr)
            return None
        return idx

    def fetch(self):
        r = rules(self.home)
        site = self.site_index()
        if site:
            listed = {urllib.parse.urlparse(p["markdown"]).path: p for p in site["pages"]}
            paths = sorted(listed)
            how = f"llms-index.json format {site['format']}"
        else:
            locs = re.findall(r["loc"], get(f"{self.base}/{r['sitemap']}"))
            paths = sorted({r["page_markdown"].format(path=urllib.parse.urlparse(u).path) for u in locs
                            if not any(s in urllib.parse.urlparse(u).path for s in r["skip"])})
            listed = {}
            how = "sitemap and rules" + (" (docs-format.json)" if (self.home / "docs-format.json").exists() else "")
        tmp = self.dir.with_name("docs.new")
        shutil.rmtree(tmp, ignore_errors=True)
        (tmp / "pages").mkdir(parents=True)
        (tmp / "ops").mkdir()

        def one(path):
            try:
                return path, get(f"{self.base}{path}")
            except urllib.error.URLError:
                return path, None

        pages = []
        with concurrent.futures.ThreadPoolExecutor(8) as pool:
            for path, text in pool.map(one, paths):
                if not text:
                    continue
                page_path = path.rsplit("/", 1)[0] + "/"
                meta = listed.get(path)
                slug = meta["slug"] if meta else slug_of(page_path)
                (tmp / "pages" / f"{slug}.md").write_text(text)
                if meta:
                    pages.append({"slug": slug, "url": f"{self.base}{page_path}", "title": meta["title"],
                                  "description": meta["description"], "tokens": meta["tokens"], "sections": meta["sections"]})
                    continue
                title = next((l[2:].strip() for l in text.split("\n") if l.startswith("# ")), slug)
                para = next((l.strip() for l in text.split("\n")[1:] if l.strip() and not l.startswith(("#", "!", "|", "-"))), "")
                pages.append({"slug": slug, "url": f"{self.base}{page_path}", "title": title,
                              "description": para[:200], "tokens": tokens(text), "sections": sections(text, r["heading"])})
        api = get(f"{self.base}/llms-api.txt")
        (tmp / "llms-api.txt").write_text(api)
        chunks = ops_by_lines(api, site["ops"]) if site else ops_by_rules(api, r)
        ops = {}
        for oid, c in chunks.items():
            (tmp / "ops" / f"{oid}.md").write_text(c)
            ops[oid] = {"title": c.split("\n", 1)[0][4:].strip(), "tokens": tokens(c)}
        idx = {"fetched": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "base": self.base, "read_by": how, "pages": pages, "ops": ops}
        old = json.loads(self.index_file.read_text()) if self.index_file.exists() else None
        if not pages or not ops or (old and len(pages) < len(old["pages"]) / 2):
            if old:
                self.index_file.touch()
            print(f"docs: reading the portal by {how} gave {len(pages)} pages and {len(ops)} operations"
                  + (f" against {len(old['pages'])} and {len(old['ops'])} before; the old copy is kept" if old else "")
                  + ". The portal layout may have changed: fix the rules in ~/.aiva/docs-format.json (keys: "
                  + ", ".join(RULES) + "), then  home.py docs refresh. Until then read files as they are with"
                  "  home.py docs raw <path>  (llms.txt lists them).", file=sys.stderr)
            if old or not pages:
                return
        (tmp / "index.json").write_text(json.dumps(idx, ensure_ascii=False, indent=1))
        shutil.rmtree(self.dir, ignore_errors=True)
        tmp.rename(self.dir)
        print(f"docs: {len(pages)} pages, {len(ops)} operations from {self.base} ({how})", file=sys.stderr)

    def page(self, ref):
        """A page by slug, URL, URL path or title words."""
        idx = self.index()
        ref = ref.split("#", 1)[0]
        if ref.startswith("http"):
            ref = urllib.parse.urlparse(ref).path
        want = slug_of(ref.removesuffix("index.md")) if "/" in ref else ref
        for p in idx["pages"]:
            if p["slug"] == want:
                return p
        hits = [p for p in idx["pages"] if want.lower() in p["title"].lower() or p["slug"].endswith(want)]
        if len(hits) == 1:
            return hits[0]
        sys.exit(f"no single page {ref!r}" + (f"; candidates: {', '.join(p['slug'] for p in hits[:10])}" if hits
                                             else "; list them with  home.py docs toc"))

    def text(self, p):
        return (self.dir / "pages" / f"{p['slug']}.md").read_text()


def cmd(a, home, host, docs_base=None):
    d = Docs(home, host, docs_base)
    if a.docs_cmd == "refresh":
        d.index(refresh=True)
        return
    if a.docs_cmd == "raw":
        url = a.path if a.path.startswith("http") else f"{d.base}/{a.path.lstrip('/')}"
        try:
            print(f"source: {url}\n\n" + get(url))
        except urllib.error.URLError as e:
            sys.exit(f"cannot read {url} ({e})")
        return
    if a.docs_cmd == "toc":
        if not a.page:
            idx = d.index()
            for p in idx["pages"]:
                print(f"{p['slug']:55} {p['tokens']:>6}t  {p['title']} — {p['description']}")
            print(f"\n{len(idx['pages'])} pages; {len(idx['ops'])} operations (home.py docs op <OperationId>). "
                  f"Read one: home.py docs read <slug>[#anchor]")
            return
        p = d.page(a.page)
        print(f"{p['title']}  {p['url']}  ({p['tokens']} tokens)\n{p['description']}\n")
        for s in p["sections"]:
            print(f"{'  ' * (s['level'] - 2)}{p['slug']}#{s['anchor']}  ({s['tokens']}t)  {s['title']}")
        return
    if a.docs_cmd == "read":
        p = d.page(a.ref)
        text = d.text(p)
        if "#" in a.ref:
            want = a.ref.split("#", 1)[1].lower()
            s = next((s for s in p["sections"] if s["anchor"] == want), None) or \
                next((s for s in p["sections"] if want.replace("-", " ") in s["title"].lower()), None)
            if not s and not p["sections"]:
                print(f"source: {p['url']} (no sections were read on this page; the whole page follows)\n")
                print(text)
                return
            if not s:
                sys.exit(f"no section {want!r} in {p['slug']}; sections: home.py docs toc {p['slug']}")
            text = "\n".join(text.split("\n")[s["from"] - 1:s["to"]])
            print(f"source: {p['url']}#{s['anchor']}\n")
        else:
            print(f"source: {p['url']}\n")
        print(text)
        return
    if a.docs_cmd == "op":
        idx = d.index()
        if a.operation not in idx["ops"]:
            raw = d.dir / "llms-api.txt"
            lines = raw.read_text().split("\n") if raw.exists() else []
            at = next((i for i, l in enumerate(lines) if f"Operation id: `{a.operation}`" in l), None)
            if at is not None:
                start = next((i for i in range(at, -1, -1) if lines[i].startswith(("## ", "### "))), at)
                end = next((i for i in range(at + 1, len(lines)) if lines[i].startswith(("## ", "### "))), len(lines))
                print(f"(read from the raw llms-api.txt: the copy holds no section for it)\n")
                print("\n".join(lines[start:end]))
                return
            near = [o for o in idx["ops"] if a.operation.lower() in o.lower()][:10]
            sys.exit(f"no operation {a.operation} in llms-api.txt" + (f"; close: {', '.join(near)}" if near else ""))
        print((d.dir / "ops" / f"{a.operation}.md").read_text())
        return
    if a.docs_cmd == "find":
        idx = d.index()
        a.text = " ".join(a.text) if isinstance(a.text, list) else a.text
        words = [w.lower() for w in a.text.split()]
        hits = []
        for p in idx["pages"]:
            lines = d.text(p).split("\n")
            starts = [(1, "", p["title"])] + [(s["from"], s["anchor"], s["title"]) for s in p["sections"]]
            for k, (start, anc, title) in enumerate(starts):
                end = starts[k + 1][0] - 1 if k + 1 < len(starts) else len(lines)
                chunk = lines[start - 1:end]
                body = "\n".join(chunk).lower()
                if not all(w in body for w in words):
                    continue
                n = sum(body.count(w) for w in words) + 5 * sum(w in title.lower() for w in words)
                score = n / (tokens(body) ** 0.5)
                line = next((l.strip() for l in chunk if all(w in l.lower() for w in words)), "") or \
                    next((l.strip() for l in chunk if words[0] in l.lower()), "")
                ref = f"{p['slug']}#{anc}" if anc else p["slug"]
                hits.append((score, ref, f"{p['title']} > {title}" if anc else p["title"], line[:180]))
        if a.api:
            for oid in idx["ops"]:
                body = (d.dir / "ops" / f"{oid}.md").read_text().lower()
                if all(w in body for w in words):
                    hits.append((sum(body.count(w) for w in words) / (tokens(body) ** 0.5), f"op {oid}",
                                 idx["ops"][oid]["title"], ""))
        hits.sort(key=lambda h: -h[0])
        for _, ref, title, line in hits[:30]:
            print(f"{ref}  {title}\n    {line}" if line else f"{ref}  {title}")
        print(f"\n{len(hits)} sections contain all of: {a.text}" + ("" if a.api else
              "  (add --api to search the operations too)") if hits else
              f"nothing contains all of: {a.text}. Try other words, fewer words, or --api.")
        return
    if a.docs_cmd == "images":
        p = d.page(a.page)
        imgs = re.findall(r"!\[([^\]]*)\]\(([^)\s]+)", d.text(p))
        if a.n is None:
            for i, (alt, src) in enumerate(imgs, 1):
                print(f"{i}. {alt}  {urllib.parse.urljoin(d.base + '/', src)}")
            print(f"\n{len(imgs)} images. Load one: home.py docs images {p['slug']} <n>" if imgs else "no images")
            return
        alt, src = imgs[a.n - 1]
        url = urllib.parse.urljoin(d.base + "/", src)
        out = d.dir / "img" / re.sub(r"[^\w.-]", "_", Path(urllib.parse.urlparse(url).path).name)
        out.parent.mkdir(exist_ok=True)
        out.write_bytes(urllib.request.urlopen(url, timeout=60).read())
        if out.suffix.lower() == ".webp" and shutil.which("sips"):
            png = out.with_suffix(".png")
            if subprocess.run(["sips", "-s", "format", "png", str(out), "--out", str(png)], capture_output=True).returncode == 0:
                out = png
        print(f"{alt}\nimage-file: {out}")
