---
name: "aiva-feedback"
description: "Write a bug report about the AIVA plugin for its authors: plugin, API and guide versions, the key level, and the recent API requests with their status and error text, plus a short story of what went wrong. Use after work with /aiva:aiva-api when something failed, a guide was wrong or missing, or the user asks to report a problem or give feedback on the AIVA skill."
---

# AIVA plugin feedback

1. Run `home.py report` (in the desktop app through the MCP tool `run_write`; in a terminal
   `python3 ${CLAUDE_PLUGIN_ROOT}/skills/aiva-api/home.py report`). It writes
   `~/.aiva/feedback/<date>-<time>.md` with the versions, the key level, the last 30 requests and the
   lessons of the last 7 days. Successful requests are one line of operations with counts; failed ones are
   a table (operation, method, status, error text), and the same failure repeated in a row is one row with
   a count. It never writes a key, an email, an account name or a request or answer body. `--last N`
   takes another number of requests.
2. Fill in the placeholders from this conversation. Do not paste bodies, phone numbers, names or keys.
   - *Summary*: one to three lines, the problem and where it is.
   - *What happened*: what the user wanted, the steps you took, what you expected and what you got.
   - *Findings*, each finding under one heading: *Plugin* (scripts, MCP tools, install), *Platform* (API
     answers and behaviour) or *Guide* (a guide or docs page wrong or missing). Name the operation and the
     guide section. Write `none` under a heading with no finding.
   Write the whole file back with `home.py write feedback/<file>` and the file in `stdin`.
3. Show the whole file to the user. They send it to the plugin authors themselves. In the desktop
   app the user gets the file into the chat by adding the folder `~/.aiva/feedback` with *Add folder*.
