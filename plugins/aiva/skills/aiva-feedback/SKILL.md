---
name: "aiva-feedback"
description: "Write a bug report about the AIVA plugin for its authors: plugin, API and guide versions, the key level, and the recent API requests with their status and error text, plus a short story of what went wrong. Use after work with /aiva:aiva-api when something failed, a guide was wrong or missing, or the user asks to report a problem or give feedback on the AIVA skill."
---

# AIVA plugin feedback

1. Run `home.py report` (in the desktop app through the MCP tool `run_write`; in a terminal
   `python3 ${CLAUDE_PLUGIN_ROOT}/skills/aiva-api/home.py report`). It writes
   `~/.aiva/feedback/<date>-<time>.md` with the versions, the key level, the last 30 requests
   (operation, method, status, error text) and the lessons of the last 7 days. It never writes a key,
   an email, an account name or a request or answer body. `--last N` takes another number of requests.
2. Write the section *What happened* from this conversation: what the user wanted, the steps you
   took, the request or guide where it went wrong, what you expected and what you got. Name the
   operation and the guide section. Do not paste bodies, phone numbers, names or keys. Replace the
   placeholder line with `home.py write feedback/<file> ` and the whole file in `stdin`.
3. Show the whole file to the user. They send it to the plugin authors themselves. In the desktop
   app the user gets the file into the chat by adding the folder `~/.aiva/feedback` with *Add folder*.
