# Apifonica Claude marketplace

The Claude plugin marketplace of Apifonica.

## Plugins

| Plugin | What it does | Skills | MCP server |
|---|---|---|---|
| `aiva` | Lets Claude work with AIVA (Apifonica Voice Agents, v3) through the Apifonica API with your own API key. | `/aiva:aiva-api`, `/aiva:aiva-feedback` | `aiva-mcp` |

In Claude Code a skill is called as `/<plugin>:<skill>`: `/aiva:aiva-api`. The Claude desktop app
shows the skill name alone: `/aiva-api`. So every skill name starts with its plugin name.

## Install

### Claude Code

```text
/plugin marketplace add apifonica/claude-marketplace
/plugin install aiva@apifonica
```

Restart Claude Code after the install.

### Claude desktop app

Add the marketplace by its link, then install `aiva` from it:

```text
https://github.com/apifonica/claude-marketplace
```

If the search on the Plugins page does not find `aiva`, install it from a terminal:

```text
claude plugin install aiva@apifonica
```

On the first start the skill sets itself up and guides you through adding your API key.

## Examples

In Claude Code type the commands below. In the desktop app type them without `aiva:`, for example
`/aiva-api list my scenarios`.

```text
/aiva:aiva-api list my scenarios
/aiva:aiva-api show the agents and their routings
/aiva:aiva-api make a test call of scenario "Booking" to +491701234567
/aiva:aiva-api what changed in the API since the last version?
/aiva:aiva-feedback the test call failed with 422
```

`/aiva:aiva-feedback` writes a bug report for the plugin authors: the plugin, API and guide versions,
the recent requests with their status, and your short story. It saves the report as a file in
`~/.aiva/feedback/`.

## Update

Each release raises the plugin version. The installed plugin changes only when the version changes.

**Claude desktop app.** The marketplace does not sync by itself.

1. Plugins → Add → Manage marketplaces.
2. Next to `claude-marketplace`, open `⋯` and sync it. The synced commit changes.
3. Open `aiva` in *Your plugins* and update it.
4. If the version of `aiva` stays the same, remove the plugin, install it again from the
   marketplace, and start a new chat.

Your profiles and keys stay. They live in the system key store and in `~/.aiva`, not in the plugin.

**Claude Code.** `/plugin marketplace update apifonica`, then `/plugin update aiva@apifonica`, then
restart Claude Code.

The skill guides of `aiva` come from the docs portal and update by themselves.
