# PingBuddy

**Your agents, on the clock.** PingBuddy runs your coding agents (Claude Code, Codex, agy, OpenCode, Gemini) on a
schedule. You write a task once: what to do, which agent, which folder, which MCP tools, and when. PingBuddy starts
the agent on your computer at that time, keeps the transcript and the result, and can ping you in Pingset and Ping Mail.

It has two parts:

- **Server** (Docker, FastAPI + SQLite in `/data`): accounts, tasks, schedules, the run queue, history, the web app
  at `/app/`, MCP at `/mcp`. It never starts agents itself.
- **Runner** (`runner.py`, one standard-library file served at `/runner.py`, Python 3.9+): runs on the computer
  that has the agent CLIs, takes runs from the server and starts the agents.

## Safety first

Agents run unattended with their autopilot flags (`--dangerously-skip-permissions`,
`--dangerously-bypass-approvals-and-sandbox`, `--yolo` …). That is only acceptable when the machine's own sandbox is
the boundary: put your sandbox shims first on `PATH` (the service keeps the `PATH` you install it with). The runner
calls the bare agent names and never uses `sudo`. Each run is confined to a folder inside the runner's `roots`.
When a run ends, anything it left running in its process group is stopped.

## Server

```sh
cp server/.env.example server/.env      # optional
docker compose -f server/docker-compose.yml up -d --build
# or, without Docker:
pip install . && PINGBUDDY_DATA=./data pingbuddy serve
```

Open `http://100.64.0.1:8750/`, make the owner account (passwords need 10+ characters), then make a **runner** key
in Settings. Keep the server on a private network (Tailscale, WireGuard); it speaks plain HTTP.

Other commands: `pingbuddy create-key --email you@example.com --name pc --scope runner`,
`pingbuddy reset-password --email you@example.com`, `pingbuddy demo --port 8751` (a throwaway server with made-up
tasks; sign in as `demo@example.com` / `demo-password-1`).

Settings (env): `PINGBUDDY_PORT` 8750, `PINGBUDDY_BIND` 0.0.0.0, `PINGBUDDY_DATA` /data, `PINGBUDDY_TZ` UTC,
`PINGBUDDY_REGISTRATION` closed, `PINGBUDDY_PUBLIC_URL` (for links in mails), `PINGBUDDY_HISTORY_DAYS` 90.

`server/deploy.sh [ssh-host]` copies the project to a server, builds the image, runs the tests inside it with no
network, and restarts only if they pass.

## Runner

```sh
curl -fsS http://100.64.0.1:8750/runner.py -o ~/pingbuddy-runner.py
python3 ~/pingbuddy-runner.py setup --server http://100.64.0.1:8750 --key pbk_…
python3 ~/pingbuddy-runner.py status
python3 ~/pingbuddy-runner.py install-service    # systemd user unit on Linux, LaunchAgent on macOS
```

The config is `~/.config/pingbuddy/runner.json` (mode 600):

```json
{"server": "http://100.64.0.1:8750", "key": "pbk_…", "name": "my-pc", "agents": ["claude", "codex"],
 "slots": 2, "workdir": "~/Desktop/pingbuddy-tasks", "roots": ["~/Desktop"],
 "commands": {}, "mcp": {"smartmail": {"url": "http://127.0.0.1:8770/mcp", "headers": {"Authorization": "Bearer smk_…"}}}}
```

- A task's `folder` is relative to `workdir` (empty means `task-<id>`) or absolute; its real path must be inside one
  of `roots`.
- `mcp` lists the MCP servers a task may ask for by name in its `tools`.
- `commands` replaces how an agent is started, as an argument list. `{model}`, `{effort}`, `{resume}` and `{prompt}`
  are filled in (an argument whose value is empty is left out), `"{mcp}"` expands to the MCP arguments, and without
  `{prompt}` the prompt goes to stdin. Example: `{"claude": ["claude", "-p", "--output-format", "stream-json",
  "--verbose", "--model={model}", "--resume={resume}", "{mcp}"]}`.

## Modes: fresh, visible, ping

A task's mode decides how the runner starts the agent (needs `tmux` on the runner for visible and ping):

- **Fresh** (the default): a new headless session each run.
- **Visible**: the CLI's own interactive screen in a tmux session `pb-<run id>` on the runner, with the prompt as
  the first message. The run page shows `ssh -t <runner> tmux attach -t pb-<id>` to watch or type along. The run
  ends when the CLI exits or goes quiet (the screen stays the same and the CLI uses almost no CPU for 90 s; for
  Claude its own status file says so); a question on the screen ends it as "needs you" with the screen as the
  question. The session stays open an hour afterwards, so you can attach and steer.
- **Ping**: types the prompt into an agent session you already keep open in tmux (`ping_target`, picked in the
  task editor from the sessions the runner sees). PingBuddy only types into sessions whose CLI runs inside
  agent-jail (bwrap), and never closes them; Stop sends Escape.
- **Continue** on a finished run with a conversation (Claude, Codex, OpenCode) reopens it in a new visible run.
  Also `POST /api/v1/runs/<id>/continue {"text": "…"}` and the MCP tool `continue_run`.

Optional `runner.json` keys: `tmux_socket` (a tmux `-L` socket name; empty = your default tmux server),
`idle_s` (90), `keep_min` (60), `log_s` (15).

## Agents

An agent is a helper you chat with. It lives in its own folder (`~/Desktop/agents/<slug>` by default; it must be
inside the runner's `roots`), keeps one conversation going across turns, and remembers things in `MEMORY.md`.

- Make one in the web app, with `POST /api/v1/agents {"name": "Trader", "role": "…"}` or the MCP tool
  `create_agent`. Its first turn writes `AGENT.md` from the role.
- Chat with it from Pingset: make a bot in Pingset (`POST /api/v1/agents` there gives a `psb_…` key), set the
  Pingset URL in Settings, and save the key on the agent. PingBuddy long-polls Pingset for messages and answers there.
- Skills come from Tasteful: set its URL and key in Settings and list taste keys (`writing/short-replies`) on the
  agent. Each turn gets them in `SKILLS.md`.
- After every turn the runner commits the folder (`git init` the first time), so each change to memory or
  instructions is a commit you can look at or revert.

## Pings

The **Pings** page decides what a finished run sends, and where: one row per event (`reply`, `needs_you`, `result`,
`failed`) with a chat switch (the agent's Pingset chat), mail off / always / if long (Ping Mail) and a priority.

- Long replies (over 1,500 characters by default) go to the chat cut short with "… the full reply is in Ping Mail."
  and in full by mail, when a mail goes out. Agent mails share one thread per agent (`agent-<slug>`); answering an
  agent's question by mail becomes its next turn in the same chat.
- Quiet hours hold results (replies, questions and failures still go out) and send them together when they end:
  one chat message per agent and one "Held results" mail. An agent can have its own active hours and routes.
- A daily digest mail lists the last 24 hours, built from the database. Failed sends are tried again 3 times over
  10 minutes. `GET /api/v1/pings` and the MCP tool `list_pings` show what went out.

## Agent mailboxes

With Ping Mail 0.3.0 or newer linked in Settings, every agent gets its own address, `<slug>@agents`, shown with a
Copy button on its page. Mail to that address, or a reply in one of its threads, becomes a turn in the agent's
conversation, and the answer goes back as "Re: …" in the same thread.

- PingBuddy opens the mailbox when the agent is saved and long-polls its inbox. The read position is kept in the
  database, so a restart neither repeats mail nor misses it. Mail that was already there when the mailbox opened
  never starts a turn.
- Mails that come in while a turn runs are joined into one next turn. Mail turns don't count against the agent's
  turns per day.
- Attachments (up to 10 MB each) are saved in the agent's folder as `work/mail/<mail id>/<name>` and are left out
  of its commits.
- An agent's other mails also go out from its mailbox, so replies to them come back through the mailbox. The
  per-mail reply watcher is only used for tasks without an agent and with an older Ping Mail.
- On an older Ping Mail the agent page says "Ping Mail 0.3.0 or newer is needed" and everything else works as before.

## Development

```sh
uv venv .venv && uv pip install -e '.[test]'
.venv/bin/python -m pytest -q
```

The API is described in `CONTRACT.md` and the behaviour in `docs/PRODUCT.md`. MIT licensed.
