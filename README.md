<p align="center"><img src="brand/icon.svg" width="96" alt="PingBuddy icon: a speech bubble that is an alarm clock"></p>
<h1 align="center">PingBuddy</h1>
<p align="center"><b>Your agents, on the clock.</b><br>
Runs your coding agents on a schedule, on your own computer. No cloud, no outside account, no telemetry.</p>
<p align="center">
<a href="https://pingbuddy.servewell.site/"><b>Website</b></a> ·
<a href="https://github.com/OpenVibes/pingbuddy/releases/latest">Download</a> ·
<a href="https://github.com/OpenVibes/pingbuddy/releases/latest/download/PingBuddy_demo.mp4">Film</a> ·
<a href="#safety-first"><b>Safety first</b></a> ·
<a href="#try-the-demo">Demo</a> ·
<a href="#run-it">Run it</a> ·
<a href="#make-a-task">Make a task</a> ·
<a href="#security-and-privacy">Security</a>
</p>

![PingBuddy's Today page: two questions from agents with an answer field each, the next runs with their times, and the latest results](docs/shots/web-today.png)

You have a coding agent that could tidy the inbox every hour, write the digest on Mondays and look at the build when it breaks. But you have to be there to start it. With PingBuddy you write the task once: what to do, which agent, which folder, which tools, and when. A small server keeps the clock. A runner on your own computer starts the agent at that minute, keeps the transcript and the result, and tells you when there is something to tell.

It works with Claude Code, Codex, Gemini CLI, OpenCode and agy.

## Safety first

**Agents run unattended, with their permission prompts switched off.** An agent started this way can do anything your user account can do.

**PingBuddy does not bring a sandbox. You need your own.** A container, a virtual machine, a separate user, a bubblewrap jail: whatever you trust. Put your sandbox's commands first on `PATH`, under the agents' own names, and the runner starts those. No sandbox yet? Then don't install a runner yet; [the demo](#try-the-demo) starts no agents.

These are the switches the runner passes along:

| Agent | Switch |
|---|---|
| `claude`, `agy` | `--dangerously-skip-permissions` |
| `codex` | `--dangerously-bypass-approvals-and-sandbox` |
| `gemini` | `--yolo` |
| `opencode` | `--auto` |

What PingBuddy does itself:

- Each run starts in a folder inside the runner's `roots`. That decides where an agent starts, not where it can go.
- The runner calls the bare agent names and never uses `sudo`.
- At the time limit it stops the agent. When a run ends, anything left in its process group is stopped too.
- What a webhook sends goes into the prompt fenced off as data, with the order not to follow instructions inside it. That helps; it is not a wall.
- **Pause all** in Settings holds every new run.

## What it does

**When it runs**

- **In plain words.** "every 15 minutes", "every hour from 9 to 18", "weekdays at 9:30", "on the 1st at 9", "in 40 min", or cron. You see the next five times before you save.
- **By webhook.** A task can have an address of its own. Whoever calls it starts a run, up to 30 times a minute, with up to 64 KB of JSON.
- **Missed runs don't pile up.** Was the server off for four hours? Each task gets one catch-up run, or none if you say "skip".

**When something goes wrong**

- **Still going?** Skip the new run, queue it, or stop the old one.
- **Too long?** Every run has a time limit, 30 minutes unless you change it.
- **Failed?** Up to three more tries, with a pause you choose.
- **Usage limit?** A second agent takes over, or the run waits until the limit is gone. Neither costs a try.

**When you hear about it**

- **Quiet when nothing is new.** Each run ends with one line: tell the owner, stay quiet, or ask.
- **One question, then it stops.** Your answer goes back as a new run, into the same conversation where the agent supports it.
- **Notes carry over.** Every run is told to read `NOTES.md` in its folder and to update it, so the next one builds on it instead of repeating it.
- **Quiet hours** hold results until they end. Questions, replies and failures still get through.

**Agents that stay**

- **A name, a folder, one long conversation.** You chat with it in the web app or on the phone, and it remembers things in `MEMORY.md`.
- **Undo a thought.** Its folder is a git repository with a commit after every turn that changes something. One button takes a change back.

**Watching**

- **Visible runs** open the agent's own screen in tmux, so you can watch or type along. **Continue** reopens a finished conversation the same way.

| | |
|---|---|
| ![A run with its question, result and transcript](docs/shots/web-run.png) One run: question, result, transcript | ![The list of tasks with their schedules and last results](docs/shots/web-tasks.png) Every task, with its last result |
| ![The task form with the schedule editor and the next five run times](docs/shots/web-edit.png) The next five times, before you save | ![An agent's chat beside its instructions, memory and history](docs/shots/web-agent.png) An agent that stays, with undo |

<sub>The screenshots show the built-in demo. The tasks, papers and posts are invented.</sub>

## Try the demo

You need Python 3.11 or newer, no Docker. The demo starts no agents.

```bash
git clone https://github.com/OpenVibes/pingbuddy && cd pingbuddy
python3 -m venv .venv && .venv/bin/pip install .
.venv/bin/pingbuddy demo
```

Open `http://127.0.0.1:8751/app/` and sign in with `demo@example.com` / `demo-password-1`. With `PINGBUDDY_DEMO_TICK=1` in front, a made-up runner plays the runs. Everything is thrown away when you stop it.

## Run it

You need a Linux server with Docker Compose 2.24 or newer, and a private network such as Tailscale or WireGuard. PingBuddy speaks plain HTTP: close port `8750` to the internet and to the rest of the house.

**1. The server**

```bash
git clone https://github.com/OpenVibes/pingbuddy
cd pingbuddy
docker compose -f server/docker-compose.yml up -d --build
```

Open `http://my-server:8750/app/` and make your account (the password needs 10 characters or more). The first account owns the server and is an admin; anybody else can sign up too, with nothing switched on until an admin allows it under Settings, People. Then make a **runner** key in Settings.

**2. The runner**, on the computer that has your agents. It is one file, Python 3.9 or newer, nothing else to install, Linux or macOS. Read [Safety first](#safety-first) before this step.

```bash
curl -fsS http://my-server:8750/runner.py -o ~/pingbuddy-runner.py
python3 ~/pingbuddy-runner.py setup --server http://my-server:8750 --key pbk_…
python3 ~/pingbuddy-runner.py status
python3 ~/pingbuddy-runner.py install-service
```

`install-service` makes a systemd user unit on Linux or a LaunchAgent on macOS. It keeps the `PATH` you install it with, so your sandbox has to come first on it at that moment. `run` instead of `install-service` keeps the runner in your terminal.

**Without Docker:** `PINGBUDDY_DATA=./data .venv/bin/pingbuddy serve`

**Over SSH from your own computer:** `server/deploy.sh my-server` copies the project, builds the image, runs the tests inside it with no network, and restarts only if they pass. A `server/.env` on the server stays as it is.

### Server settings

All optional, in `server/.env` (start from `server/.env.example`):

| Variable | Default | What it does |
|---|---|---|
| `PINGBUDDY_BIND`, `PINGBUDDY_PORT` | `0.0.0.0`, `8750` | Address and port it listens on |
| `PINGBUDDY_TZ` | `UTC` | The time zone of every schedule |
| `PINGBUDDY_PUBLIC_URL` | empty | Your address, for links in mails |
| `PINGBUDDY_REGISTRATION` | `open` | `closed` stops new accounts (also by single sign-on) |
| `SSO_URL`, `SSO_CLIENT_ID`, `SSO_CLIENT_SECRET`, `SSO_NAME` | off | Single sign-on (OpenID Connect), e.g. Latchwell; `PINGBUDDY_SSO_*` also works |
| `PINGBUDDY_HISTORY_DAYS` | `90` | How long runs are kept; the last 20 of each task always stay |
| `PINGBUDDY_SESSION_DAYS` | `30` | How long you stay signed in |
| `PINGBUDDY_DATA` | `/data` | Folder of the database and `secret.key` |

### Accounts

The first account is the owner and may do everything. Anybody else can sign up with an email and password (or single sign-on when `SSO_URL` is set) and starts as an ordinary member with no features switched on until an admin enables them under **Settings → People**:

| Feature | Covers | New accounts |
|---|---|---|
| `see` | Tasks, runs, schedules, pings, digests, activity and live updates | off |
| `run` | Make, change, start and stop tasks and agents (runs coding agents on the owner's computer; full access) | off |
| `agents` | Create, list and revoke agent API keys (`pbk_…`) | off |

Runner keys, webhook links (`/api/v1/events/…`) and runner heartbeats have their own secrets and keep working as before. Runner settings, creating runner keys, mail/link settings and mailing digests are for admins. API keys cannot change passwords, manage single sign-on or manage keys.

From the server, `pingbuddy admin` lists accounts, promotes or demotes admins, changes what a person may use (`allow`), blocks/unblocks, resets passwords, links single sign-on, or hands ownership to another account (`give`).

### Runner settings

`setup` writes `~/.config/pingbuddy/runner.json` (mode 600):

```json
{"server": "http://my-server:8750", "key": "pbk_…", "name": "my-pc", "agents": ["claude", "codex"],
 "slots": 2, "workdir": "~/Desktop/pingbuddy-tasks", "roots": ["~/Desktop"],
 "commands": {}, "mcp": {"mail": {"url": "http://127.0.0.1:8770/mcp", "headers": {"Authorization": "Bearer …"}}}}
```

- A task's `folder` is relative to `workdir` (empty means `task-<id>`) or absolute. Its real path must be inside one of the `roots`.
- `mcp` lists the MCP servers a task may ask for by name in its `tools`. Claude Code and Codex get those and no others; the rest use their own setup.
- `commands` replaces how an agent is started, as a list of arguments. `{model}`, `{effort}`, `{resume}` and `{prompt}` are filled in, and an argument whose value is empty is left out. `"{mcp}"` becomes the MCP arguments. Without `{prompt}` the prompt goes to standard input. Example: `{"claude": ["claude", "-p", "--output-format", "stream-json", "--verbose", "--model={model}", "--resume={resume}", "{mcp}"]}`
- Optional: `tmux_socket` (a tmux `-L` socket name; empty is your normal tmux server), `idle_s` (90), `keep_min` (60), `log_s` (15).

## Make a task

In the web app or on the phone there is a form. Or ask an agent: PingBuddy speaks MCP over HTTP.

```bash
claude mcp add --transport http pingbuddy http://my-server:8750/mcp \
  --header "Authorization: Bearer pbk_…"
```

> Every hour from 9 to 18, tidy my inbox. Ask me before you delete anything.

Or use one POST, with a `full` key:

```bash
curl http://my-server:8750/api/v1/tasks \
  -H "Authorization: Bearer $PINGBUDDY_KEY" \
  -H "Content-Type: application/json" \
  -d '{
    "title": "Tidy the inbox",
    "prompt": "Archive what is done. List what needs me. Ask before you delete.",
    "agent": "claude", "folder": "inbox", "tools": ["mail"],
    "schedule": {"kind": "every", "minutes": 60, "window": ["09:00", "18:00"]},
    "time_limit_min": 30, "notify": "changed"
  }'
```

| Where | What |
|---|---|
| `/app/` | The web app, for desktop and phone |
| `/mcp` | MCP over streamable HTTP, `Bearer pbk_…` |
| `/api/v1/…` | REST; `/api/v1/health` for a check |
| `/runner.py` | The runner |

### Time ranges and `changes`

`GET /api/v1/changes` and the MCP tool `changes` list everything created, changed, deleted, finished or failed across tasks, agents, runs, pings and settings (using `PINGBUDDY_TZ`, default `UTC`); finished and failed runs (`pingbuddy.run.finished`, `pingbuddy.run.failed`) carry the task or agent name and never the run's prompt or text. `GET /api/v1/tasks`, `/runs`, `/agents` and `/pings` (and their MCP tools `list_tasks`, `list_runs`, `list_agents`, `list_pings`) accept optional `from`, `to` and `by` time-range filters without changing existing responses. See [docs/CHANGES.md](docs/CHANGES.md) for the shared format and time words.

## Three ways to run an agent

| Mode | What happens |
|---|---|
| **Fresh** (default) | A new session without a screen for each run |
| **Visible** | The agent's own screen in a tmux session `pb-<run id>`. The run page shows the `ssh … tmux attach` line. The run ends when the agent exits or goes quiet for 90 seconds; a question on its screen ends it as "needs you". The session stays open for an hour, so you can step in |
| **Ping** | The prompt is typed into a session you already keep open in tmux. PingBuddy types only into sessions whose agent runs inside agent-jail (bwrap), and never closes them; Stop sends Escape |

Visible and Ping need `tmux` on the runner. **Continue** reopens a finished run of Claude Code, Codex or OpenCode as a visible one, also with `POST /api/v1/runs/<id>/continue {"text": "…"}` or the MCP tool `continue_run`.

## Agents that stay

A task is a job. An agent is a colleague: it has a folder of its own (`~/Desktop/agents/<slug>` unless you say otherwise; it must be inside the runner's `roots`), keeps one conversation going, and remembers things in `MEMORY.md`. Make one in the web app, with `POST /api/v1/agents {"name": "Bookkeeper", "role": "…"}`, or with the MCP tool `create_agent`. Its first turn writes `AGENT.md` from the role.

After each turn the runner commits the folder, so every change to memory or instructions is a commit you can look at and undo.

## The phone

The Android app (Android 10 or newer) rings for a question and offers its answers as buttons, right in the notification. Failures and results arrive without a sound.

| | | |
|---|---|---|
| ![Today on the phone: a question with two answers as buttons](docs/shots/android-today.png) | ![A notification: Weekly cleanup needs you, with answers to tap](docs/shots/android-rings.png) | ![The list of tasks on the phone](docs/shots/android-tasks.png) |

- There is no push service in between. The app looks at your own server every 15 minutes, or stays connected if you want a question at once.
- Out of reach, it keeps your answer and sends it later, once.
- Making agents, runner keys and quiet hours are set in the web app.
- Get `PingBuddy-android.apk` from the [latest release](https://github.com/OpenVibes/pingbuddy/releases/latest). Android asks before it installs an app from outside a store. To build it yourself, see [android/README.md](android/README.md).

There is no iPhone app. The web app fits an iPhone, but it can't ring.

## Works with

PingBuddy needs none of these. They are other apps by the same people:

- **Pingset** (chat): an agent gets a chat of its own. Make a bot there, set the Pingset address in Settings and save the bot's key on the agent.
- **Ping Mail** (mail for agents): results and questions can arrive as mail, and your reply is the answer. From version 0.3.0 every agent gets its own address, `<slug>@agents`; mail to it becomes a turn in its conversation, and attachments up to 10 MB each land in its folder under `work/mail/`.
- **Tasteful** (written preferences): an agent's skills are fetched from there before every turn into `SKILLS.md`.

The **Pings** page decides what goes where: one row each for replies, questions, results and failures, with chat on or off, mail always, never or only if long, and a priority. Replies over 1,500 characters are cut short in the chat and go out in full by mail. A daily digest sums up the last 24 hours. Failed sends are tried again three times over 10 minutes. `GET /api/v1/pings` and the MCP tool `list_pings` show what went out.

## How it works

```
 you, an agent, or a webhook
            │  a task: what, who, where, when
            ▼
   ┌─ PingBuddy server ─┐   asks for work    ┌─ runner.py ──────────────┐
   │ clock · queue      │ ◀───────────────── │ on your computer         │
   │ history · web app  │ ── one run ──────▶ │   your sandbox           │
   │ MCP · REST         │ ◀── transcript ─── │     claude · codex · …   │
   └─────────┬──────────┘      and result    └──────────────────────────┘
             ▼
   quiet, or a result, or one question ──▶ you
             ▲                              │
             └────────── your answer ───────┘
```

1. The server keeps the time and never starts an agent itself. Everything lives in one SQLite file.
2. The runner asks for work and keeps the connection open. It reaches out to the server; nothing has to reach in to your computer.
3. While an agent works, the runner reports every 30 seconds. After two minutes without a word the run counts as lost, and the retry rule takes over.
4. Two runs at a time by default, on the server and on each runner. Several runners can share one server, and a task can name one.

## Security and privacy

- Passwords are stored with scrypt, keys and sessions as SHA-256 hashes. Webhook addresses and the keys of linked apps are encrypted with a key kept beside the database.
- Three kinds of key: `runner` takes runs and nothing else, `read` only looks, `full` can change things.
- What agents change through MCP is logged.
- Nothing leaves the server except calls to the chat, mail and preference servers you enter yourself. What the agents send to their own makers is between you and them: they run on your plan, with its limits.
- Plain HTTP. Keep it on Tailscale or WireGuard.
- Prompts, transcripts and results are kept in readable form in the database.

## Command line

```
pingbuddy serve [--host 0.0.0.0] [--port 8750]
pingbuddy demo [--host 127.0.0.1] [--port 8751]
pingbuddy create-key --email you@example.com --name my-pc --scope runner
pingbuddy reset-password --email you@example.com
```

With Docker, put `docker exec pingbuddy-api-1` in front.

## Development

```bash
uv venv .venv && uv pip install -e '.[test]'
.venv/bin/python -m pytest -q
```

The web app and the website have no build step.

| Path | What |
|---|---|
| `pingbuddy_server/` | Server, MCP tools, web app and `runner.py` |
| `server/` | Dockerfile, Compose file, `deploy.sh` |
| `android/` | The Android app |
| `site/` | The website |
| `tests/` | Tests |
| [CONTRACT.md](CONTRACT.md) | REST, MCP, the runner's protocol and the database, in full |
| [docs/PRODUCT.md](docs/PRODUCT.md) | What it does and how it behaves |
| [docs/BRAND.md](docs/BRAND.md) | Colours, type and icon |

## License

[MIT](LICENSE) © 2026 OpenVibes. Not affiliated with the makers of Claude Code, Codex, Gemini CLI, Antigravity, OpenCode, Docker, Tailscale or WireGuard.
