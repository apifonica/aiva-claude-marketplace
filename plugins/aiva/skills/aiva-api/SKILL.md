---
name: "aiva-api"
description: "Work with AIVA (Apifonica Voice Agents, v3) through the Apifonica API with your own API key: build, change, publish and test scenarios and their components (classifiers, Edge Functions, audio), set up agents, numbers, routings, contacts, segments and automations, read test calls back, manage accounts and keys of a tenant, and answer questions about how the platform works from its docs portal. A low-level Python client checks every request against the server's own specification. Use when asked to build, extend, fix or debug an AIVA or Apifonica voice agent, voicebot, scenario, automation or contact list, or how to do something in AIVA (собрать, создать, поправить сценарий, голосовой агент, автоматизация, контакты)."
---

# AIVA v3 API

This skill works with one AIVA account (or a tenant) through the public API, with the user's own
API key. It has three parts:

1. **A low-level client.** `account_api.py` (Account API) and `tenant_api.py` (Tenant API) send any
   operation by its operation id. Before sending, they check the request against the specification
   the server publishes. `auth.py` gives them the key of the selected profile.
2. **Guides.** The main actions are described as guided processes (sagas): in which order the objects
   are made, what each step needs, how to check it and how to undo it. They point at operation ids
   and schemas; they do not repeat fields.
3. **Your own helpers.** Code a task needs (a scenario builder, a CSV transform, a report) is written
   by Claude per task in `~/.aiva/helpers/` on top of the client.

The guides are the tested path, not a limit. Anything the API offers can be done with the client
directly.

## Start

Every time this skill starts, before the first request:

1. Read the profiles (`profiles` in the desktop app, `auth.py list` in a terminal).
2. Write one line: `AIVA API connector started. Current profile: <name> (<key level> key)`, for example
   `AIVA API connector started. Current profile: main (account key)`. No host, no environment, no test or live mark.
   When the profiles end with a `plugin update:` line, add one more line with the new version and
   the steps of *Update* below.
   When any answer carries an `instructions update:` line, run `home.py skill` at once (`run_read`),
   read its output whole and follow it in place of this text.
   When there is exactly one profile and it is not selected, select it with `profile_use` (`auth.py use <profile>`)
   and write the line for it. When there are several and none is selected, write
   `AIVA API connector started. No profile selected.` and go to step 4.
3. When there is no profile yet, write `AIVA API connector started. No profile yet.` and guide the
   user through the setup, one step per message:
   1. Tell the user where to issue a key in the console: ⋯ → Profile → API keys → Issue key (an
      account-level key is preferred). Wait until the user says the key is ready.
   2. Ask for a profile name (default `main`), then run `profile_add` (`auth.py add <profile>` in
      a terminal). The key goes into a hidden dialog, never into the chat.
   3. `profile_add` checks the key with one read request. Say the key level and the account it
      reached.
4. When there are several profiles and none is selected, or the user's request does not make clear which one to use
   (no profile name in it), ask the user in the chat which profile to
   use. Show each profile name with its key level, never a key. Select the answer with `profile_use`
   (`auth.py use <profile>` in a terminal), then go on.

## Where the API is

| | Cloud (default) |
|---|---|
| API host | `https://api.aiva.apifonica.com` |
| Specification | `/v1/a/openapi.yaml` (Account API), `/v1/t/openapi.yaml` (Tenant API), no key needed |
| Changelog | `/v1/changelog.md`, no key needed |
| Docs portal | `https://docs.aiva.apifonica.com`; read it with `home.py docs` (below) |
| Console | `https://aiva.apifonica.com`; the call links of `home.py guide scenario` use it |

An on-premises installation has its own host: `auth.py add <profile> --base https://<host>`.

## Decision tree: what to read next

Start every task with `home.py guide map`: for each task it names the portal pages to read, the
operations to `show`, the guide section with the tested order and its undo, and the traps that change
what you send. The guides below hold the sagas and the facts that only the skill has.

The guides are part of the docs portal, and the plugin carries no copy. `home.py guide <name>`
downloads them from the portal (`/skill/aiva-v3-api/`), keeps them in `~/.aiva/cache/<host>/guides/`
and checks for a new version every 4 hours and after a plugin update, by itself; neither you nor the user runs a sync: `scenario` (scenarios, classifiers, Edge Functions, audio,
templates, test calls), `diagnose` (what happened on a call and why), `sms` (SMS from a scenario), `results` (call results to the customer's system),
`agent` (numbers, agents, routings, contacts, segments, automations), `tenant` (accounts, partners,
users, keys, roles, tenant templates). The command prints the source and the API version the guides
were checked against. When the portal has never answered, the command says the guides are not
available, and every later guide command and reconcile tries again: read the portal by page (*The docs portal* below) and say so to the user. A
question about how something works, or an idea to look for: *The docs portal* below. Something no
guide covers: `home.py docs find <words> --api`, then `account_api.py show <operationId>`.

**The specification and the portal are the sources; the guides are the tested path through them.**
Read the source before you build: reading is cheap, a wrong first try is not. Do not save tokens on
reading a page or an operation; save them on retries.
- A rule of one operation (what it refuses, what a field means, what a name form is) is in
  `show <operationId>`: it prints the whole description of the operation and of its group, every
  parameter and the body schema. Read it before you rely on a guide line about that operation.
- A concept (variables and `contact.*` fields, contacts, segments, agents, bricks) is a page of the
  portal: `home.py docs find`, then `home.py docs read <page>#<section>`.
- Before you tell the user that the API or the portal does not say something, search for at least
  two phrasings with `home.py docs find … --api` and `account_api.py ops`.

## The docs portal

`home.py docs` keeps a copy of the portal in `~/.aiva/cache/<host>/docs/`: every guide page, cut
into sections, and every operation of the API reference. It is fetched again after 24 hours and
when `home.py changelog` finds a new API version. In the desktop app it runs through `run_read` like
every `home.py` read, so it works when the VM has no network.

```text
home.py docs toc                      every page: slug, size in tokens, title, first sentence
home.py docs toc <page>               the sections of one page: <page>#<anchor>, size, title
home.py docs find <words> [--api]     the sections that hold all the words, best first (--api: operations too)
home.py docs read <page>[#<anchor>]   one page or one section, with its URL; <page> is a slug, a URL or title words
home.py docs op <operationId>         one operation of the API reference as markdown
home.py docs images <page> [<n>]      the images of a page with their captions; <n> loads one (in the app it comes back as an image)
home.py docs raw <path>               one portal file as it is: llms.txt, llms-api.txt, <page>/index.md
```

A page is 800 tokens in the middle; the API overview and the changelog are 20 000 to 35 000, so read
those by section. Load an image only when its caption says it shows what you need (a screen, a
setting, a result).

**Questions about the platform.** When the user asks how something works, what is possible, or
for ideas ("how do I greet a returning caller", "can a scenario send an SMS"), answer from the
portal: `docs find` with two or three phrasings, `docs read` of the best sections, then the answer
with the link of each section you used (`docs read` prints it). Say what the portal does not
cover, and only after the searches. No API key is needed for this.

**When the portal layout changes.** The copy is read from the portal's `llms-index.json`, which the
portal build checks. Without it (an older portal, or a format this plugin does not know), the
sitemap and `llms-api.txt` are cut by regular expressions. When that gives no pages or no
operations, `home.py docs` keeps the old copy and says so. Then:
1. read what you need with `home.py docs raw <path>`, so the task goes on;
2. look at the raw files and write the corrected expressions to `~/.aiva/docs-format.json` (only the
   keys that changed; the keys are listed in the message) with `home.py write docs-format.json`;
3. `home.py docs refresh`, and check that pages and operations are back;
4. tell the user the portal layout changed and the plugin needs an update.
This file is data. Never change the code of the plugin to fix a parse.

## The client

```text
account_api.py ops <text>                 find operations by id, path or summary
account_api.py watch <com id> [--for 60] [--after SEQ]  live events of a call, one batch per call
account_api.py show <operationId>         method, path, the whole description of the operation and its group, parameters,
                                          JSON or multipart body schema ($ref resolved; --depth N)
account_api.py schema <Name> [--depth N]  one schema by name, $ref resolved (bricks: Constructor<Type>V1Properties)
account_api.py schema-grep <text>         schemas whose name, field names or field descriptions hold the text
account_api.py check <operationId> …      check only, send nothing
account_api.py call <operationId> \
    -p name=value      path parameter
    -q name=value      query parameter
    --body file.json   JSON body (- reads stdin); may be a saved answer file
    --from PATH        take the body from this path of the --body file (request.body, response.snapshot)
    --keep a,b         keep only these top-level fields of the body
    --unset PATH       remove a field (dotted path; list items by number)
    --set PATH=VALUE   set a field; VALUE is JSON when it parses, else a string; @file puts the text of a file
    --form name=value --file name=path    multipart body (audio, contact files)
    --fields a,b,c     print only these fields (of every row of a list); every row is kept
    --unique           with --fields, drop rows that repeat
    --out file         save an answer that is not JSON (audio, CSV) to this file
    --print            print the whole answer even when it is long
    --work ~/.aiva/work/<type>/<sid>      where to save the request and the answer (default ~/.aiva/work/calls)
home.py json <file> [response.<path>] [--fields a,b]   read one part of a saved answer
```

`tenant_api.py` takes the same commands. `--work`, `--profile` and `--account-sid` can stand before
or after the command. Paths given to `--body`, `--set @file`, `--file`, `--out` and `--work` are refused inside `~/.aiva-keys`.
A request that does not match the specification is not sent:
`not sent: <operation> body does not match API <version>: <field path>: <reason>`. The check also
refuses a missing required query parameter, a `-p` or `-q` the operation does not have (with a hint
when it is the other kind), and a top-level body field the schema does not name, because the server
ignores such a field without an error. When `--fields` names a field the answer does not have, a
note on stderr lists the real fields.

**Edit a body on the computer that sends it.** A body that is already a file (written once, or saved
with an earlier answer) is changed with `--from`, `--keep`, `--unset` and `--set`, in this order,
and is never pasted into the chat again. Examples:

- publish the draft you just saved: `call PatchScenario -p id=scn_… --body work/scenario/scn_…/012-PatchScenario.json
  --from request.body --unset draft --set revision=<revision of the save answer>`;
- create an Edge Function from a code file: `call AdapterEdgePostFunctions --set slug=… --set code=@work/edge/<slug>.ts`;
- a key that holds a dot goes in as JSON: `--set 'variables={"last_question.answer": "3"}'`.
- a field the schema types as a string keeps digits as a string: `--set recipient=34657286769`.

`check` with the same flags shows whether the edited body matches the specification, and sends nothing.

**Every answer is a file.** Each `call` saves the request and the whole answer as the next numbered
file of the work folder (`work/calls/007-GetScenariosList.json`), and stderr names it (`saved: …`).
stdout has the status line, then the JSON when it is short (8000 characters or less). A longer
answer prints a summary instead: its size, its top-level fields and one line per row (id, name,
status, version). Read the part you need from the file: `home.py json work/calls/007-….json
response.items.0.constructor.forest`. An exit code other than 0 means a status ≥ 400.
Each record names the API host and the profile it came from.

**An answer that is not JSON** (a voice sample, a recording, an audio file, a CSV export) is saved
byte for byte as its own file next to the record (`work/calls/008-AdapterTtsPostEngine.mp3`), or to
`--out <file>`; stderr names it (`body file: …`). Never read audio into the chat. After you make
audio (TTS voice samples, a recording), offer the user two ways to get it: `open_file` plays it on
this computer; or, to have the files in the chat (another device, a file card), the user adds the
folder `~/.aiva/work/tts` (or the folder stderr named) to the chat with *Add folder*, and you then
share the files from it. In a terminal, give the user the path.

The specification is cached in `~/.aiva/cache/<host>/` and fetched again after 24 hours, or when
`home.py changelog` finds a newer running version.

## How the tools run

`<skill>` is the folder of this file, shown when the skill loads.

**Claude Code (terminal).** Run the scripts directly with the skill's own Python:
`~/.aiva/venv/bin/python <skill>/account_api.py call …`. `auth.py` reads the key from the system key
store itself.

**Claude desktop app and cloud sessions.** The shell runs in a Linux VM that cannot reach the
system key store of the computer, often cannot see `~/.aiva`, and may have no network. So the scripts run on the Mac
through the MCP tools of this plugin. Their full names end in `plugin_aiva_aiva-mcp__<tool>` (for
example `mcp__…plugin_aiva_aiva-mcp__run`); when they are deferred, load them by searching the tools for
`aiva`.

| MCP tool | Does |
|---|---|
| `profiles` | lists the profiles (never a key) |
| `profile_add` | opens a hidden dialog for the key (macOS; elsewhere it names the terminal command), stores it in the system key store, checks it |
| `profile_use` | selects the profile every request uses |
| `profile_target` | sets the account a tenant or partner key acts in; without an account, the user picks one from a list |
| `profile_mark` | records whether the profile works in a test account (ask the user first) |
| `profile_remove` | deletes a profile and its key after the user confirms in a dialog |
| `profile_check` | one read request with the selected key |
| `run_read` | runs `account_api.py`, `tenant_api.py` or `home.py` on the Mac with the arguments you give, and returns its output; it refuses any API request other than GET or an operation the specification marks `x-stores-nothing` (a validation, for example), and `home.py write` and `lessons add` |
| `run_write` | the same, and it also sends POST, PUT, PATCH and DELETE requests and writes files; use it only for a change the user agreed to |
| `open_file` | opens a file under `~/.aiva/work` with its default app on macOS, Windows or Linux (a voice sample plays), or shows it in the file manager |

- Every read goes through `run_read`, every change through `run_write`. The user can allow `run_read`
  always and confirm each `run_write` call in the app.
- Pass the arguments to `run_read` or `run_write` exactly as on the command line, for example
  `["call", "GetScenario", "-p", "id=scn_…"]`.
- Both start in `~/.aiva` on the Mac, so paths are relative to it: `--body work/scenario/scn_…/scenario.json`.
- Files in `~/.aiva` go through `home.py` when the VM cannot see the folder: `home.py cat <file>`,
  `home.py json <file> <path>`, `home.py ls [dir]`, `home.py grep <text>`, and `home.py write <file> [--append]` (through `run_write`) with the
  content in `stdin` (a body, a lesson, a helper's output). A JSON body can also go straight into
  `stdin` with `--body -`. When the user added `~/.aiva` as a folder of the session, read and write
  the files directly instead.
- **A body passes through the chat once.** Write it to `~/.aiva` with `home.py write` (or send it
  with `--body -` and use the saved answer file later). Every next request with a changed version of
  it uses `--body <that file>` with `--from`, `--keep`, `--unset` and `--set`.
- stdout of `run_read` and `run_write` is cut after 60000 characters; the saved answer file is always whole.
- When *Start* did not select a profile (no profile, or several and none selected), `run_read` and `run_write` ask the user in a macOS dialog itself as a fallback. A
  tenant or partner key with no target account gets a list of its accounts the same way, and the call
  runs again with the account the user picked.
- Helpers that need no key (build a body, transform a file) run in the VM as usual.
- Never ask for a key in the chat, and never tell the user to run `auth.py` in a
  terminal while the MCP tools answer. A profile is asked in the chat only as *Start* says.

## Key levels

`add` and `check` read `GetProfile` and keep `user.level` in the profile: `account`, `partner` or
`tenant` (`unknown` for a key without a user, which gets `403 no_user_principal` there). `profiles`
shows it. What each level reaches (spec headers `X-Account-Sid` and `X-Tenant-Sid`):

| Level | Account API | Tenant API |
|---|---|---|
| `account` | its own account; no header needed, another account is refused | no access |
| `partner` | only accounts bound to its partner; `X-Account-Sid` is required, another account answers as not found | its partner's accounts and users |
| `tenant` | any account of its tenant; `X-Account-Sid` is required | everything of the tenant; `X-Tenant-Sid` only for a key with no tenant of its own |

- The target account of a partner or tenant key is part of the profile (`auth.py target <acc_…>`, or
  the MCP `profile_target`); the client sends it as `X-Account-Sid` on every Account API request.
  Every request also carries `X-Trace-ID` (new for each request) and `X-User-Sid`, so the API log
  can find the requests of one user.
  `--account-sid <acc_…>` changes it for one call.
- The client refuses before sending: an Account API call from a partner or tenant key with no target
  account (`not sent: needs a target account …`), and a Tenant API call from an account key.
- Before a write with a partner or tenant key, say which account the write goes to.
- The level belongs to the key's user on the server and can change. `profiles` shows when it was
  last read (`checked …`). On a `403` or a `scope_conflict` answer the client reads `GetProfile`
  again and updates the saved level; when it changed, stderr says so and the request is checked
  again by the new level.

## Setup (once per person)

- **The skill home is `~/.aiva`.** All local files live there and only there; it holds no API key.

  ```text
  ~/.aiva/
    config.json        selected profile and the profiles (name, storage, base URL, key level,
                       owner, target account)
    venv/              the skill's own Python
    cache/<host>/      the specification and the changelog, one copy each
    work/<type>/<sid>/ request and answer files per resource: scenario/scn_…, agent/…, segment/…
    work/calls/        request and answer files of calls with no --work
                       (the saved scenarios are also the brick examples: home.py grep)
    helpers/           code Claude writes for tasks
    lessons.md         what the skill learned
  ```

  In the desktop app, ask the user once to click "Add folder" and choose `~/.aiva` (create it first
  with `mkdir -p ~/.aiva`; Cmd+Shift+. shows hidden folders in the picker).
- **Python.** `python3 -m venv ~/.aiva/venv && ~/.aiva/venv/bin/python -m pip install keyring pyyaml jsonschema`.
  In a terminal, run this command yourself on the first start. In the desktop app the MCP server
  creates the venv and installs the packages by itself on its first run.
- **API key, by profile.** The user issues a key in the console (⋯ → Profile → API keys → Issue key;
  an account-level key is preferred). Then `profile_add` in the desktop app, or
  `~/.aiva/venv/bin/python <skill>/auth.py add <profile>` in a terminal. The key goes into a hidden
  prompt (terminal or macOS dialog), is stored in the system key store as one entry per profile
  (`aiva-api/<profile>`), and is checked with one read request. The first read on macOS shows a
  Keychain dialog: "Always Allow" lets this Python read that one entry. If the user refuses the key
  store, `add <profile> --insecure-file` keeps the key in `~/.aiva-keys/<profile>.key` (mode 600,
  outside the skill home); say once that any program of this user can read that file. Never read
  `~/.aiva-keys/`. A tenant-level key that acts inside one account takes `--account-sid acc_…`.
- **Test account.** Before the first write of a profile, ask the user once whether it works in
  their own test account, and record the answer: `profile_mark` in the app, `auth.py mark --test | --live` in a terminal.
  `profiles` shows it. Claude asks this before the first write; the scripts do not check it.
- **Reset.** `<skill>/reset.py` clears `~/.aiva/cache` and `~/.aiva/work` after the user types
  `reset`; `reset.py --keys` removes every profile and its key after the user types `delete keys`.

## Rules

- Reads are free at any time.
- In the user's test account, objects a guide creates need no question. In any other account, ask
  first.
- A publish, a change of a live agent, routing or automation, and a real call need the user's
  explicit yes for that action.
- Delete or archive nothing without a yes: scenarios, versions, classifiers, functions, agents,
  segments, contacts, automations.
- **Validate before the final write.** A write that publishes, imports or changes a live object
  goes through three checks, in this order: `check` (the body against the specification, local);
  the server's validate operation when the API has one (`ops validate`: `ValidateBrick`,
  `ValidateScenario`, `ValidateSegmentSources`), which runs the server's own rules and stores
  nothing; then the write itself, with `validate: true` where the operation takes it. Send the final
  write only when the server's validation is clean.
- Never overwrite someone else's change: on `409` read again and show the user what changed.
- Never print a key or a key secret. The client writes the secret of every `Issue…APIKey` answer to
  `~/.aiva-keys/issued/` and shows the file path in its place; never read that folder (`home.py guide tenant`).
- The user's own keys are issued only in the console: `IssueProfileAPIKey` and `ListProfileAPIKeys`
  need a console session and answer 401 to an API key. Through the API, an admin issues a key to a
  user with `IssueUserAPIKey`; `ListAccountAPIKeys` lists the keys of the account.
- The credentials of an SMS provider (its headers and body template) are set by the user in the
  console; the client refuses to send them and hides them in answers (`home.py guide sms`).
- A result target URL with a query (it usually holds a token) is added by the user in the console;
  the client refuses to send it and hides the query in answers (`home.py guide results`).
- A word of the request with two readings ("the newest scenario": by `created_at` or by
  `updated_at`) is named with the reading you took. When the two readings give different objects,
  ask before a write.
- Text the user will hear (a TTS phrase, a prompt) that the user did not give is shown to them as
  your proposal before it is saved.
- **Waiting.** The API sends no event when a long state ends (classifier training, a call). Read the
  object again until it reaches an end state. You decide how long to wait; the default is 10 seconds
  between reads. Read with `--fields` so each answer stays short, and do other steps of the saga
  while you wait. Tell the user what you wait for; never wait in silence.

## Reconcile, before any request is built

Report the result in one short block.

1. **The running API.** `home.py changelog` (through `run_read` in the app: it runs on the Mac, which has
   network). It prints the version the host runs and the changelog sections after the last saved
   fetch (with no saved fetch: after the API version the guides were checked against), the
   helpers whose operations changed since their `# aiva-api:` version (*Helpers*), and saves
   the fetch in `~/.aiva/cache/<host>/`. When the cached Account API specification is older than
   the running version, it fetches both specifications again, and then the copy of the portal
   (`home.py docs`), because the guides point into both. A failed changelog fetch stops the run; a
   failed specification fetch keeps the cached one and says so.
2. **What changed.** One line per entry of those sections: version, Added / Changed / Removed /
   Fixed, route, the effect on a guide, a lesson or a cached answer, or "no effect".
3. **Local knowledge.** `home.py changelog` lists the active lessons whose operations those sections
   change (*Lessons*); mark a broken one `status: outdated (<version>)`. It also checks every
   reference of the guides against the running specification and the portal copy, and lists the
   operations the guides name that those sections change (`home.py guide check` runs the same check
   alone). A guide rule a change breaks: follow the changelog, write the corrected rule as a lesson,
   and tell the user the guides need an update.

When the API answers in a way a guide does not expect, read the changelog again.

## Lessons

`~/.aiva/lessons.md` holds what the skill learned in earlier runs on this computer. Read and write it
only with `home.py lessons`, so every entry has the same form:

```text
home.py lessons [<words>] [--all]     the active lessons (--all: every status) that hold all the words
home.py lessons add --rule "<rule>" [--op A,B] [--symptom "<what was sent and what came back>"] [--source <ref>]
home.py lessons compacted             record the compaction (below)
```

- **Before a task**, read the lessons of the operations it uses: `home.py lessons <operationId>`.
- **Add a lesson** when a refusal needed more than one try, a guess was wrong, or the user corrected
  you, and only after `home.py docs find … --api` and `show` found nothing: the lesson holds what the
  portal and the specification do not say. Put in the operations, the error code and the field path.
  No key, no account data, no ids of accounts, scenarios, contacts or people.
- **Reconcile** (`home.py changelog`) lists each active lesson whose operation a new changelog section
  changes: check it, and set its `status:` to `outdated (<version>)` when the change breaks it.
- **Compaction, once a week.** When `home.py changelog` or `home.py lessons` says the lessons are
  due, read them all (`--all`) and rewrite the file with `home.py write lessons.md`:
  1. merge lessons that say the same thing; keep the lowest id;
  2. for each lesson, search the portal and the specification again (`home.py docs find … --api`,
     `show`); when they now say it, drop the lesson and name the source in your report;
  3. drop `outdated` lessons older than one API version;
  4. keep the form above, then run `home.py lessons compacted`.
  Tell the user which lessons hold a rule the portal should have: those are fixes for the portal, and
  each one makes the skill smaller.

## Helpers

A helper is a short Python script in `~/.aiva/helpers/` that Claude writes for a task: build a constructor from a graph, convert a customer's CSV to source rows,
compare two scenario versions. Rules:

- **Write a helper when a task repeats.** When the same chain of calls comes a second time (copy
  a classifier: read it, create it, wait for training, try it; build and publish a scenario; import
  contacts), or one task needs many calls of the same shape, put the chain in a helper and run the
  helper instead of the single calls. Tell the user which helper you wrote and what it does.
- Look in `~/.aiva/helpers/` first (`home.py ls helpers`): a helper for the task may already exist.
- The first line after the shebang is `# aiva-api: <version>`, the running API version the helper
  was written and checked for. The helper calls operations by their operation id, so the reconcile
  can find them.
- **Keep helpers current.** `home.py changelog` lists each helper older than the running API with
  the operations it uses that a newer changelog section names. Update those helpers before you run
  them: read the sections, change the code, run `check` on the bodies it builds, and set the
  `# aiva-api:` line to the running version. A helper with no changed operation gets the new
  version in that line only.
- A helper prepares data and calls the client; it never holds a key and never sends HTTP itself.
- It can be run again and gives the same result, so a change is repeatable.
- In the Claude app a helper runs in the VM, which has no key: there it builds bodies and prints the
  calls, and Claude sends them through `run_write`.

## Feedback

When a request, a guide or the client did not work as this skill says, offer `/aiva:aiva-feedback` at the
end of the task: it writes a report file for the plugin authors with no key and no data.

## Update

When a check says the plugin is too old (for example `the portal guides need plugin X or newer`),
a `plugin update:` line names a newer version, or the user asks how to update, give these steps.
An API answer `426 plugin_outdated` means the server refuses this plugin version: stop the task,
tell the user that the plugin must be updated to continue, and give the same steps:

- **Claude desktop app.** Plugins → Add → Manage marketplaces. Next to `claude-marketplace`, open
  `⋯` and sync it. Check that the synced commit changed. Then open `aiva` in *Your plugins* and
  update it. An open chat needs no restart: at the next call the MCP server restarts itself with the
  new code, and the answer carries an `instructions update:` line that loads the new instructions.
  If the version of `aiva` does not change, remove the plugin, install it again from the
  marketplace, and start a new chat. Profiles and keys stay: they live in the system key store and
  `~/.aiva`, not in the plugin.
- **Claude Code.** `/plugin marketplace update apifonica`, then `/plugin update aiva@apifonica`,
  then restart Claude Code.
