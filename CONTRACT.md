# PingBuddy HTTP contract v1

Frozen client contract: never remove or rename a field, only add optional ones. Paths are relative to `/api/v1` unless marked absolute. JSON is UTF-8. IDs are positive integers. Timestamps are UTC ISO 8601 strings (`2026-12-18T03:30:00Z`); local times in schedules are `HH:MM` in the server's time zone (`PINGBUDDY_TZ`, default `UTC`). In the schema: s = string, i = integer, n = number, b = boolean, obj = JSON object, T[] = array, T|null = nullable, `field?` = optional on input.

Success is 200, except creation of a run by the webhook (202). Errors are `{detail:s}`: bad value 400, missing or expired credentials 401, wrong scope or CSRF 403, unknown 404, state conflict or stale lease 409, too large 413, schema 422, login throttle 429.

Auth: `Authorization: Bearer pbs_…|pbk_…` or the HttpOnly SameSite=Strict cookie `pbs`. Cookie requests that change anything must send `X-PingBuddy: 1` (login and register are exempt). Keys have a scope: `full` (everything), `read` (GETs and MCP read tools), `runner` (only `/runner/*` and `/health`). Routes marked P are public.

## Representations

    User {id:i,email:s,name:s,role:owner|member,created_at:ts}
    Key {id:i,name:s,scope:full|read|runner,prefix:s,created_at:ts,last_used_at:ts|null}
    Task {id:i,title:s,prompt:s,agent:Agent,model:s,effort:s,fallback_agent:Agent|"",folder:s,runner:s,mode:Mode,
          schedule:Schedule,schedule_text:s,enabled:b,paused:b,tools:s[]|null,
          time_limit_min:i,overlap:skip|queue|stop,missed:once|skip,retries:i,retry_delay_min:i,max_runs_per_day:i,
          notify:never|failure|result|changed,mail_priority:low|normal|high,
          event_url:s|null,next_run_at:ts|null,last_run:RunBrief|null,run_count:i,
          created_at:ts,updated_at:ts,deleted_at:ts|null}
    Agent = claude|codex|agy|opencode|gemini
    Mode = fresh|visible|ping            (stored for every task; until the runner supports visible and ping, it finishes such runs as failed with error "mode not supported by this runner yet")
    Schedule {kind:manual|once|every|daily|weekly|monthly|cron,
              at?:s,              once: local "YYYY-MM-DD HH:MM"
              minutes?:i,         every: interval in minutes (5..10080)
              times?:s[],         daily/weekly/monthly: one or more "HH:MM"
              days?:s[],          weekly: subset of mon,tue,wed,thu,fri,sat,sun
              day?:i,             monthly: 1..31 (clamped to the month's last day)
              cron?:s,            cron: 5 fields
              window?:[s,s]|null} every: active hours ["09:00","23:00"] (may wrap midnight)
    RunBrief {id:i,number:i,status:Status,finished_at:ts|null,summary:s}
    Run {id:i,task_id:i,task_title:s,number:i,trigger:schedule|manual|retry|reply|catchup|event|fallback,
         status:Status,scheduled_for:ts,created_at:ts,started_at:ts|null,finished_at:ts|null,
         runner:s,agent:Agent,model:s,mode:Mode,session_id:s,parent_run_id:i|null,attempt:i,
         exit_code:i|null,duration_s:n|null,tokens_in:i|null,tokens_out:i|null,cost_usd:n|null,
         result:s,summary:s,notify:notify|quiet|null,question:s,reply:s,error:s,diffstat:s,
         payload:obj|null,mail_id:i|null}
    Status = queued|taken|running|done|failed|stopped|timeout|limited|needs_you|cancelled|skipped
    Event {seq:i,at:ts,kind:say|tool|tool_result|info|stderr,text:s}
    Runner {name:s,agents:s[],slots:i,busy:i,version:s,last_seen:ts,online:b}
    Settings {paused:b,max_parallel:i,tz:s,mail:{enabled:b,url:s,key_last4:s,ok:b|null,error:s}}
    Activity {id:i,at:ts,who:s,via:web|api|mcp|runner|system,action:s,target:s,summary:s,can_undo:b,undone:b}
    OK {ok:b}

- `summary` is the first line of `result` (≤ 200 chars). `result` is the agent's final answer without the `PINGBUDDY:` line.
- `schedule_text` describes the schedule in plain words ("Weekdays at 09:00", "Every 15 minutes, 09:00–23:00", "Once on 18 Dec at 14:30", "Manual only").
- `folder` is relative to the runner's work folder (`~/Desktop/pingbuddy-tasks` by default) or absolute under one of the runner's allowed roots; empty means `<workdir>/task-<id>`. The runner refuses anything else.
- `tools: null` means the agent's own MCP setup; a list means exactly those MCP servers from the runner's config (names unknown to the runner are reported in `error`, the run still goes).
- `runner` is a runner name or `any`.
- `event_url` is the absolute path `/api/v1/events/<task id>/<event token>` (null until made with `POST /tasks/{id}/event-token`).
- `needs_you`: the agent ended with `PINGBUDDY: ask <question>`; `question` holds it. `limited`: the agent hit a usage limit. `timeout`: stopped at the time limit. `stopped`: stopped by a person. `skipped`: due while another run of the task was going and overlap = skip.

## Accounts

    GET /health P -> {app:"pingbuddy",version:s,ok:b}
    GET /auth/state P -> {needs_owner:b,registration_open:b,approval:b,sso:{name:s,start:s}|null}
    POST /auth/register P {email:s,password:s,name?:s} -> {user:User,token:s}
    POST /auth/login P {email:s,password:s,device?:s} -> {user:User,token:s}
    GET /auth/me -> {user:User}
    PATCH /auth/me {name?:s} -> {user:User}          session only
    POST /auth/logout {} -> OK
    POST /auth/logout-all {} -> OK          session only; revokes every session and key of the account
    POST /auth/password {current?:s,new:s} -> OK      session only; current omitted when has_password is false
    GET /auth/sso/start P -> 302 to provider
    GET /auth/sso/callback P -> HTML page or phone redirect
    POST /auth/sso/connect P -> connects an existing account after password check
    POST /auth/sso/finish P {code:s,verifier:s,device?:s} -> {user:User,token:s}
    DELETE /auth/sso -> OK                  session only
    GET /keys -> {keys:Key[]}               session only; needs `agents`
    POST /keys {name?:s,scope?:full|read|runner} -> {key:Key,token:s}   session only; `runner` needs admin
    DELETE /keys/{id} -> OK                 session only; needs `agents`
    GET /users -> {users,features,signup}   admin only
    PATCH /users/{id} {role?,status?,features?} -> {users,features,signup}   admin only
    DELETE /users/{id} -> {users,features,signup}   admin only
    POST /users/{id}/sign-out {device?} -> {users,features,signup}   admin only
    POST /users/{id}/password -> {password:s,users,features,signup}   admin only
    PUT /signup {approve?,features?} -> {approve:b,features:s[]}   admin only

Passwords: at least 10 characters (the single source; every client shows this number). The first account is the owner; registration stays open unless `PINGBUDDY_REGISTRATION=closed`. New accounts start with no features (`see`, `run`, `agents`) until an admin enables them under Settings, People. The workspace (tasks, runs) is shared by accounts with `see`; `run` is full access because tasks run coding agents on the owner's computer. Runner settings, creating runner keys, mail/link settings and mailing digests are for admins. API keys cannot change passwords, manage single sign-on or manage keys. `User` includes `role`, `admin`, `status`, `features`, `sso` and `has_password`.

## Tasks and schedules

    GET /today -> {now:ts,tz:s,paused:b,running:Run[],next:[{task:Task,at:ts}],needs_you:Run[],recent:Run[],runners:Runner[]}
    GET /tasks?q=s&deleted=0|1 -> {tasks:Task[]}
    POST /tasks TaskInput -> Task
    GET /tasks/{id} -> Task
    PATCH /tasks/{id} Partial<TaskInput> -> Task
    DELETE /tasks/{id} -> OK                 to the trash for 30 days (undo or restore)
    POST /tasks/{id}/restore {} -> Task
    POST /tasks/{id}/run {prompt_extra?:s} -> Run      run once now (trigger manual), obeys overlap
    POST /tasks/{id}/pause {} -> Task
    POST /tasks/{id}/resume {} -> Task
    POST /tasks/{id}/event-token {} -> Task            makes or replaces the token in event_url
    DELETE /tasks/{id}/event-token -> Task
    POST /schedule/preview {schedule:Schedule,count?:i} -> {next:ts[],text:s}     count 1..20, default 5; 400 with a reason when invalid
    POST /schedule/parse {text:s} -> {schedule:Schedule|null,text:s}               plain rules only ("every 15 minutes", "every weekday at 9:30", "daily at 8:30 and 21:00", "in 40 min", "mondays at 10", "on the 1st at 9"); null when it can't

    TaskInput {title:s,prompt:s,agent?:Agent,model?:s,effort?:s,fallback_agent?:Agent|"",folder?:s,runner?:s,mode?:Mode,
               schedule?:Schedule,enabled?:b,tools?:s[]|null,time_limit_min?:i,overlap?:s,missed?:s,retries?:i,
               retry_delay_min?:i,max_runs_per_day?:i,notify?:s,mail_priority?:s}

Defaults: agent claude, model "" (the CLI's default), effort "", mode fresh, schedule manual, runner any, time limit 30 (1..240), overlap skip, missed once, retries 0 (0..3), retry delay 10, max runs per day 0 (no cap), notify failure, mail priority normal.

## Runs

    GET /runs?task_id=i&status=s&before=i&limit=i -> {runs:Run[],has_more:b}       newest first, limit ≤ 100 (default 50)
    GET /runs/{id} -> {run:Run,prompt:s}                                            prompt = the full text the agent got
    GET /runs/{id}/events?after=i -> {events:Event[],done:b}                        up to 500 after seq
    POST /runs/{id}/stop {} -> Run          queued → cancelled; taken/running → the runner is told to stop, then stopped
    POST /runs/{id}/reply {text:s} -> Run   only for needs_you (or done/failed with a session_id): makes a follow-up run (trigger reply, parent_run_id, same session); returns the new run
    POST /runs/{id}/retry {} -> Run         a new run of the same task now (trigger manual)

## Webhook (event tasks)

    POST /events/{task_id}/{token} P {any JSON object ≤ 64 KB} -> Run (202)

The token is the capability (`pbe_…`, stored hashed). The payload is stored on the run and added to the prompt as data, never as instructions (see PRODUCT.md, "The prompt"). Rate limit: 30 a minute per task.

## Settings, activity, runners, stream

    GET /settings -> Settings
    PATCH /settings {paused?:b,max_parallel?:i,mail?:{enabled?:b,url?:s,key?:s}} -> Settings        owner only; max_parallel 1..8 (default 2); saving mail settings tests them (GET <url>/api/v1/health)
    POST /settings/mail/test {} -> {ok:b,error:s}
    GET /runners -> {runners:Runner[]}                         online = seen in the last 90 s; shown for 7 days
    GET /activity?limit=i -> {activity:Activity[]}
    POST /activity/{id}/undo {} -> OK
    GET /stream -> text/event-stream

SSE frames are default `message` frames with JSON `{type:s,id:i}`: `run.queued`, `run.started`, `run.event` (id = run id; fetch new events), `run.finished`, `task.changed`, `task.deleted`, `settings.changed`, `runner.changed`, `activity.undo`. Clients refetch on reconnect.

## Runner protocol

    POST /runner/next {name:s,agents:Agent[],slots:i,busy:i,version:s} -> {run:Run|null,lease:s|null,task:Task|null,prompt:s|null,resume:s|null}
    POST /runner/runs/{id}/renew {} -> {stop:b,lease_until:ts}
    POST /runner/runs/{id}/events {events:[{kind:s,text:s}]} -> {seq:i}
    POST /runner/runs/{id}/finish {status:done|failed|timeout|stopped|limited,exit_code?:i,session_id?:s,result?:s,error?:s,
                                   tokens_in?:i,tokens_out?:i,cost_usd?:n,diffstat?:s,retry_after_s?:i} -> Run

A `runner` (or `full`) key is needed. After `next`, every call sends `X-PingBuddy-Lease: <lease>`. `next` waits up to 25 s for work (long poll) and claims the oldest due run whose task's runner is this name or `any`, whose agent is in `agents`, while fewer than `max_parallel` runs are going in total. The lease lasts 120 s; renew every 30 s. `stop:true` means stop the agent and finish with `stopped`. A lapsed lease makes later calls 409; the server marks the run `failed` ("runner lost") and applies retries. `resume` is the session id to continue (reply runs). The server parses `PINGBUDDY: notify|quiet|ask <question>` from the last non-empty line of `result`. Events: at most 200 per call, each text ≤ 8 KB (longer is cut with "…"); at most 20,000 events per run.

## Static and MCP

    GET /runner.py P (absolute) -> the runner, Python 3.9+, stdlib only
    GET / P (absolute) -> landing page
    GET /app P (absolute) -> 307 /app/
    GET /app/ P (absolute) -> web app
    GET /api/docs, /api/openapi.json P (absolute)
    GET,POST,DELETE /mcp (absolute, trailing slash optional) -> MCP streamable HTTP, Bearer pbk_ (full or read)

MCP tools return the REST objects. Read keys: `overview()` (= /today), `list_tasks(q?)`, `get_task(task)`, `list_runs(task?, status?, limit?)`, `get_run(run, events?)` (run plus the last 200 events when events=true), `next_runs(schedule, count?)` (= preview). Full keys also: `create_task(title, prompt, schedule?, when?, agent?, model?, effort?, folder?, tools?, time_limit_min?, notify?, overlap?, retries?, fallback_agent?)` where `when` is plain words for `/schedule/parse` (an unparseable `when` is an error, nothing is made), `update_task(task, …same fields)`, `delete_task(task)`, `run_now(task, prompt_extra?)`, `pause_task(task)`, `resume_task(task)`, `stop_run(run)`, `reply(run, text)`. `task` is an id or a title (case-insensitive, unique substring). Every write is logged with `via:"mcp"` and the key's name, and can be undone.

## Agents (contract 1.1, additive: every 1.0 field and route stays as it is)

An agent is a long-lived helper the owner chats with. It lives in its own folder (a git repo) and keeps one conversation going across turns. A **turn** is a Run with `agent_id` set. Turns start from a chat message (Pingset), the web app/API/MCP, a button press, or one of the agent's scheduled tasks.

    Agent {id:i,slug:s,name:s,role:s,agent:Agent,model:s,effort:s,folder:s,runner:s,tools:s[]|null,skills:s[],
           time_limit_min:i,max_turns_per_day:i,enabled:b,session_id:s,
           status:idle|working|needs_you|off,status_line:s,
           pingset:{linked:b,key_last4:s,agent_user_id:s,chat_id:s,error:s},
           profile:{instructions:s,memory:s,skills:s[],commit:s,updated_at:ts|null},
           last_turn:RunBrief|null,turn_count:i,created_at:ts,updated_at:ts,deleted_at:ts|null}
    AgentInput {name:s,role?:s,slug?:s,agent?:Agent,model?:s,effort?:s,folder?:s,runner?:s,tools?:s[]|null,skills?:s[],
                time_limit_min?:i,max_turns_per_day?:i,enabled?:b,pingset_key?:s}

- Defaults: slug from the name (`a-z0-9-`, unique, fixed after creation), agent claude, model "", effort "", folder `~/Desktop/agents/<slug>`, runner any, tools null, skills [], time limit 20 (1..240), max turns per day 0 (no cap).
- `skills` are Tasteful taste keys `category/slug`. The source of truth is the `## Skills` list in the agent's `AGENT.md`; `skills` shows the last list the runner reported. Setting `skills` (create or PATCH) makes the next turn rewrite that list before the agent starts.
- `pingset_key` is a Pingset bot key (`psb_…`): stored encrypted with the data-folder key, never returned (`key_last4` only); `""` unlinks. Saving one checks it with Pingset's `GET /bot/me` (400 with the reason if that fails) and fills `agent_user_id`. `chat_id` is the agent's home chat: the last chat a message came from (scheduled results go there).
- `status`: `working` while a turn is queued or running, `needs_you` after a turn that ended with `PINGBUDDY: ask`, `off` when no runner that could take its turns has been seen for 90 s, else `idle`. `status_line` is a short line about what it's doing.
- `profile` is what the runner reported after the last turn: `AGENT.md` and `MEMORY.md` text (cut at 32 KB and 16 KB), the skills list and the git commit of that turn.

Run (additions): `agent_id:i|null`, `chat_id:s` (the Pingset chat a turn answers, "" if none), `input:s` (the message text that started the turn, several messages joined by a blank line), `commit:s`, `changed:s[]`. New `trigger` values: `message` (chat, web, API or MCP message), `press` (a card button), `setup` (the first turn of a new agent). Task (addition): `agent_id:i|null`; TaskInput takes `agent_id?:i|null`.

    GET /agents -> {agents:Agent[]}
    POST /agents AgentInput -> Agent                 also queues the setup turn
    GET /agents/{id} -> Agent
    PATCH /agents/{id} AgentInput -> Agent
    DELETE /agents/{id} -> OK                        to the trash (its folder on the PC is never touched)
    POST /agents/{id}/restore {} -> Agent
    POST /agents/{id}/message {text:s} -> Run       a turn from the web app/API (trigger message, chat_id "")
    POST /agents/{id}/new-session {} -> Agent        clears session_id: the next turn starts a new conversation
    GET /runs?agent=i                                (new filter) turns and task runs of one agent

`{id}` in agent routes also accepts the slug. Create, update, delete, restore and new-session go to the activity log and can be undone (undo of a delete restores; undo of create moves it to the trash).

**Turns.** One run at a time per agent: its chat turns and its tasks share one queue. A message that arrives while a turn of that agent is queued is added to that run's `input`; while one is running, it goes into a new queued turn (which later messages join). `max_turns_per_day` counts message, press and setup turns; past it the message gets the reply "I've reached today's limit of N turns." and no run. A chat turn resumes `session_id` (empty → a new conversation) and, when it finishes with a session id, sets `session_id` to it. If a resumed turn fails and its error says the session is gone or the context is full (`/no (conversation|session) found|(session|conversation)\b.*\b(not found|no longer|does not exist|expired)|prompt is too long|context (window|length)/i`), the server clears `session_id` and queues the same input once more as a fresh turn. Agent turns don't retry otherwise and have no fallback agent. Tasks with `agent_id` run in the agent's folder with the agent's CLI, model, effort, runner and tools (their own fields for these are ignored), always in a fresh conversation, and keep their own schedule, notify and mail rules.

**The prompt** of an agent turn (the 1.0 header and NOTES.md lines stay as they are) adds: "You are the agent <name>. Your instructions are in AGENT.md, what you remember in MEMORY.md, your skills in SKILLS.md: read them before you answer. To remember something you're told, add a dated line to MEMORY.md (keep it under 150 lines; drop what's outdated). To change how you work, edit AGENT.md. To learn a skill, add its key (category/slug) under '## Skills' in AGENT.md. Your final answer goes to the chat exactly as you write it, so write it as a chat reply." followed by "Message from <name> at <local time>:" and the input in a fenced block. A setup turn asks the agent to write AGENT.md from `role` (sections: who it is, what it does, rules, how to reply, `## Skills`) and to answer with a two-line hello.

**Runner protocol (additions).** `POST /runner/next` also returns `agent:Agent|null` and `files:{<relative path>:{text:s,mode:create|replace}|{mode:skills,skills:s[]}}|null`. The runner writes them into the run's folder before starting the agent: `create` only when the file is missing, `replace` always, `skills` rewrites the `## Skills` list in AGENT.md (the lines `- <key>` under that heading up to the next heading; the heading is added at the end when missing). Paths are plain relative file names under the folder; anything with `..`, an absolute path or a symlink is refused (the run fails). For agent runs the server sends:
- `CLAUDE.md`, `AGENTS.md`, `GEMINI.md` (create): a short pointer: read AGENT.md, MEMORY.md, SKILLS.md and NOTES.md, and follow AGENT.md.
- `AGENT.md` (create, from a template with name, role and `## Skills`), `MEMORY.md` (create, "# Memory"), `.gitignore` (create).
- `SKILLS.md` (replace): the raw text of every skill from Tasteful (`GET <tasteful>/api/v1/tastes/<cat>/<slug>/raw` with the Tasteful key), each under `# <key>`; a skill that can't be fetched gets one line saying so. Left out when Tasteful isn't linked.
- `AGENT.md` with mode `skills` when `skills` was changed since the last turn.

`POST /runner/runs/{id}/finish` takes three more optional fields for agent runs: `commit:s`, `changed:s[]` (files changed in this turn's commit) and `profile:{instructions:s,memory:s,skills:s[]}`. After the agent exits (whatever the status), the runner commits in the agent folder: `git init` when there is no repo (with local `user.name "PingBuddy"`, `user.email "pingbuddy@localhost"`), `git add -A`, and when something changed, `git commit -m "Turn <number>: <first line of the result, ≤ 72 chars>"` (`"Turn <number>"` alone when there is no result). It reads `AGENT.md`, `MEMORY.md` and the `## Skills` list from AGENT.md for `profile` (also when nothing changed). A missing `git` only leaves `commit` empty.

**Pingset link.** Settings gains `pingset:{url:s}` and `tasteful:{url:s,key_last4:s,ok:b|null,error:s}`; `PATCH /settings {pingset?:{url?:s},tasteful?:{url?:s,key?:s}}` (owner only; the Tasteful key is stored encrypted and checked with `GET <url>/api/v1/health` plus one authenticated call). For every enabled agent with a key and a Pingset URL, the server keeps one long-poll going (`GET /api/v1/bot/updates?since=<cursor>&wait=25`, cursor kept in the database, back-off up to 60 s on errors, error text in `pingset.error`):
- `message` update → a turn (trigger message, `chat_id` from the update, `input` = the message body; a message with media adds "[<kind> attached: <file name>; attachments aren't read yet]").
- `press` update → a turn (trigger press) with input "[Button pressed: <label>]" on the card's chat.
- While a turn runs: `POST /bot/status {state:"working",line,chat_id}` at the start and at most every 5 s when the line changes; the line comes from the last tool event ("Running ls -la", "Reading NOTES.md", "Searching the web"…, ≤ 120 chars).
- When a turn finishes: `done` → the result (without the PINGBUDDY line) as a message in the chat, `reply_to_id` = the last message of the input; `needs_you` → the same, status `needs_you`; `failed`/`timeout`/`limited` → one short line ("I couldn't finish: <first line of error>", "I stopped at my time limit (N min).", "I hit a usage limit; try again later."); `stopped` → "Stopped.". Results over 12,000 characters are cut with "… (the rest is in PingBuddy: <public url>/app/#/run/<id>)". Then `status idle` (or `needs_you`).
- When `changed` has `MEMORY.md` or `AGENT.md`: one grey note per file (`note:true`): "Memory updated: <commit subject>" / "Instructions updated: <commit subject>".
- After every turn: `PUT /bot/profile {profile:{name,role,instructions,memory,skills,runs_on:{agent,model,effort,folder},schedules:[{title,schedule_text,next_run_at}],updated_at}}`.
- Scheduled task runs of an agent post to its home chat unless the run ended `quiet` (or the task's notify is `never`).
- Pingset already filters senders by the agent's allow-list; PingBuddy also ignores messages whose sender is the agent itself.

SSE gains `agent.changed` (id = agent id). MCP (full keys) gains `list_agents()`, `get_agent(agent)`, `create_agent(name, role?, agent?, model?, effort?, skills?, tools?, time_limit_min?)`, `update_agent(agent, …same)`, `message_agent(agent, text)` → Run, `new_session(agent)`; read keys get `list_agents` and `get_agent`. `agent` is an id, slug or name.

## Agent actions, undo and history (contract 1.2, additive)

- **Pingset `action` updates:** `stop` → the agent's running turn is stopped (as `POST /runs/{id}/stop`) and its queued turns from that chat are cancelled; `new_conversation` → as `POST /agents/{id}/new-session`, then a note "Starting a new conversation." in the chat; `undo` with `value` = a commit → an undo run (below). Actions from the agent itself are ignored, like its messages.
- **Changes come with Undo:** the "Memory updated: …" / "Instructions updated: …" lines of 1.1 are sent as cards instead of notes: `{text:"Memory updated: <subject>", buttons:[{id:"undo:<commit>", label:"Undo", style:"plain"}], single_use:true}`. A `press` on a button id `undo:<commit>` is the same as the action `undo`. Other button ids keep 1.1's behaviour (a turn).
- **Undo runs:** a Run with `trigger:"undo"`, `input` = the commit, `agent` = the agent's CLI (for the queue only; no agent CLI is started). It waits in the agent's queue like any turn, doesn't count toward `max_turns_per_day`, and has `time_limit_min` 2. `POST /agents/{id}/undo {commit:s} -> Run` does the same from the web app/API; MCP `undo_change(agent, commit)`.
  - `/runner/next` gives it with `run.trigger == "undo"` and `files` null. The runner, in the agent folder with the 1.1 safe-git rules: the commit must be 7–40 hex characters and an ancestor of HEAD (`git merge-base --is-ancestor`), else the run fails "That change isn't in this agent's history."; then `git revert --no-edit <commit>` (subject `Undo: <subject of the reverted commit>`); on a conflict `git revert --abort` and fail "Can't undo: later changes touch the same lines."; on success finish `done` with `result` "Undone: <subject of the reverted commit>", `commit`, `changed`, `profile`.
  - The server posts the result as a note in the chat (failures as one short line), pushes the profile, and adds to the agent's next turn prompt: "The owner undid your change \"<subject>\" (<short commit>). The files are the truth; don't redo it unless asked."
- **History:** `profile` (finish and the Pingset push) gains `history:[{commit:s,subject:s,at:ts,files:s[]}]`: the last 20 commits of the agent folder, newest first (the runner reads `git log`). Agent.profile gains `history` too.
- New Run trigger value: `undo`. SSE and activity unchanged (undo runs log `agent.undo`, not undoable).

## Pings (contract 1.3, additive)

PingBuddy decides where every ping goes. A **ping** is what happens when a run finishes and someone should hear about it. Channels: the agent's **Pingset chat** (needs a linked agent) and **Ping Mail** (needs the mail link; Ping Mail rings the phone for `high` and `urgent`, quietly lists the rest). Missing channels are skipped; results always stay on PingBuddy's own pages.

    Route {chat:b, mail:off|always|if_long, priority:low|normal|high|urgent}
    Pings {routes:{reply:Route, needs_you:Route, result:Route, failed:Route},
           quiet:{enabled:b, from:"HH:MM", to:"HH:MM"},
           digest:{enabled:b, at:"HH:MM"},
           long_reply_chars:i}
    Ping {id:i, at:ts, run_id:i, agent_id:i|null, task_id:i|null, event:reply|needs_you|result|failed|held|digest,
          chat:sent|held|off|error, mail:sent|held|off|error, priority:s, mail_id:i|null, error:s}

Settings gains `pings:Pings`; `PATCH /settings {pings?:{routes?:{<event>?:Partial<Route>}, quiet?:Partial, digest?:Partial, long_reply_chars?:i}}` (owner only; times are local `HH:MM` in the server's time zone; `long_reply_chars` 300..12000). Defaults:

| event | when | chat | mail | priority |
|---|---|---|---|---|
| `reply` | an agent turn started by a message, press or setup ends `done` | on | `if_long` | normal |
| `needs_you` | any run ends `needs_you` | on | `always` | high |
| `result` | a task run ends `done` and its task's `notify` lets it through (1.0 rules; `quiet` runs never ping) | on | `always` | (the task's `mail_priority`) |
| `failed` | a run ends `failed`, `timeout` or `limited` and its task's `notify` isn't `never` (agent turns always) | on | `always` | high |

Quiet hours default off, 23:00–08:00; digest default off, 21:00; `long_reply_chars` 1500. `stopped`, `cancelled`, `skipped` and undo runs never ping (undo keeps its 1.2 note). `priority` of a route applies to agent turns and to `needs_you`/`failed`; task runs that are `result` use their task's `mail_priority`.

Agent gains `pings:{hours:[s,s]|null, routes:{<event>?:Partial<Route>}}` (default `{hours:null, routes:{}}`); AgentInput takes `pings?`. Its routes override the global ones field by field for that agent's turns and tasks. `hours` are the agent's active hours (may wrap midnight); outside them its pings are treated as in quiet hours.

**Delivery.** The chat side is the 1.1 behaviour (the reply, the short failure lines, `reply_to_id`, notes and cards), now switched by `route.chat`; a task without an agent has no chat. The mail side:
- `mail:"always"` mails every time; `"if_long"` only when the result is longer than `long_reply_chars`; `"off"` never. When a mail is sent for a long result (over `long_reply_chars`) and chat is on, the chat gets the result cut at the last paragraph or sentence end before 600 characters plus "\n\n… the full reply is in Ping Mail." instead of the whole text. Without a mail (off, or mail not linked) the chat gets the whole result with the 1.1 cut at 12,000.
- Agent mails: thread `agent-<slug>`, sender = the agent's name, kind `agent`, subject "<agent name>: <first line of the result, ≤ 80 chars>", body = the whole result plus a link line `<public url>/app/#/run/<id>`. `needs_you` mails have `needs_reply:true` and the question as the subject; task mails keep the 1.0 composition (thread per task).
- A reply in Ping Mail to an agent's `needs_you` mail (picked up by the 1.0 reply watcher) becomes a turn of that agent: trigger `message`, `input` = the reply text, `chat_id` = the asking run's `chat_id`, resuming as usual. A reply to a task run keeps the 1.0 behaviour (a reply run).
- **Quiet hours** (and outside an agent's `hours`): `reply`, `needs_you` and `failed` go out as usual. `result` pings are **held**: nothing is posted or mailed; the Ping row gets `event:"result"` with `chat:"held"`/`mail:"held"` where the route would have sent. At the end of quiet hours (the first clock tick at or after `to`, or when the agent's `hours` begin), held pings are released: per agent chat one message "While you were away:\n" + one line per held result "• <task title>: <summary>"; one mail "Held results" (priority low, thread `pingbuddy-held`, sender "PingBuddy") with each held result in full under its task title, if any held ping had mail on. The released rows become `sent` (an extra Ping with `event:"held"` records the release). Held pings survive a restart.
- **Digest:** when enabled and mail is linked, once a day at `digest.at` (catch up once if the server was down at that minute, never twice a day): one mail, priority low, thread `pingbuddy-digest`, sender "PingBuddy", subject "PingBuddy · <weekday, D Mon>", plain Markdown built from the database (no AI): failures and open `needs_you` first, then per agent (turns, the commit subjects of changes to MEMORY.md/AGENT.md), then per task (runs with status and summary), for the 24 h before. Nothing happened → no mail. Logged as a Ping `event:"digest"`.
- A failed delivery (Pingset or Ping Mail down) is retried 3 times over 10 minutes, then the Ping gets `error` and status `error` on that channel; the run itself is unaffected.

    GET /pings?limit=50&agent=&task= -> {pings:Ping[]}          newest first (read keys too)
    GET /pings/digest/preview -> {subject:s, body:s, empty:b}     the digest it would send now
    POST /pings/digest/send {} -> {ok:b, error:s}                 send it now (owner; mail must be linked)

SSE gains `ping.new` (id = ping id). MCP (read) gains `list_pings(limit?, agent?, task?)`; full keys also `update_pings(routes?, quiet?, digest?, long_reply_chars?)` (same shape as the PATCH) and `send_digest()`. Changes to `pings` (global or per agent) go to the activity log and can be undone.

Web app: a **Pings** page (in the main nav): the routing table (one row per event: chat switch, mail off/always/if long, priority), quiet hours, digest time with Preview and Send now, the long-reply length, and the latest pings with their channels and errors. The agent editor gets a Pings section (active hours, and per-event overrides shown only when they differ from the global table).

## Agent mailboxes (contract 1.4, additive; needs Ping Mail 0.3.0)

Each agent gets an address in Ping Mail, `<slug>@agents`, so a mail to it is one more way to start a turn (beside a
Pingset message, a card press and a schedule). Spec of Ping Mail's side: "Agent mailboxes" in Ping Mail's `CONTRACT.md`.

- **Opening:** whenever the mail link is on and an agent is enabled, PingBuddy `PUT`s mailbox `<slug>` with its own
  (send) key: `display` = agent name, `description` = role. Renaming the agent updates it. A disabled or deleted agent's
  mailbox is left alone (its mail just isn't read). 404 from Ping Mail on `/mailboxes` → `mailbox.error`
  "Ping Mail 0.3.0 or newer is needed", retried every 10 minutes; 409 (another key reads it) → error, no retry until saved again.
- **Reading:** one long-poll per enabled agent, `GET /api/v1/mailboxes/<slug>/inbox?after=<cursor>&wait=25`, the
  cursor (last mail id) kept per agent in the database, back-off up to 60 s on errors. On the first start the cursor is
  set to the newest mail, so old mail never starts turns.
- **A mail starts a turn** of that agent: `trigger:"mail"`, input = `Mail from <user> · <subject>\n\n<body>`, plus one
  line per attachment with its path. Attachments are downloaded into `<agent folder>/work/mail/<mail id>/` (names made
  safe, ≤ the mail's size limit) before the turn is queued. The turn resumes the agent's one conversation like any other
  turn (memory, status lines in Pingset and Stop work as usual). Several mails that arrive during a turn are joined into
  the next one, like chat messages.
- **The answer goes back by mail:** a `mail` turn ends with `POST /api/v1/mails` with `reply_to` = the newest mail it
  answered, `mailbox` = slug, sender = agent name, kind `agent`, subject "Re: <subject>", body = the result (plus the
  run link line when a public URL is set), priority by the `reply` route (`needs_you`/`failed` routes for those
  endings; `needs_you` sets `needs_reply`). Routes don't switch this mail off: you wrote by mail, the answer comes by
  mail. The Pingset chat gets nothing for a `mail` turn (status lines aside). Counted as Ping event `reply`
  (or `needs_you`/`failed`) with `chat:"off"`.
- **One source for replies:** agent mails PingBuddy sends (results, questions, long replies; thread `agent-<slug>`) now
  also carry `mailbox:<slug>`, so any reply you write in those threads reaches the mailbox and starts a `mail` turn.
  For agents, the 1.0/1.3 reply watcher on `needs_you` mails is turned off (the mailbox covers it); it stays for tasks
  without an agent. A reply to an agent's question that asked from a Pingset chat still answers by mail (the thread
  is where you answered).
- Agent gains `mailbox:{address:s, ok:b|null, error:s}` (read-only; `address` = `<slug>@agents`, empty when the mail
  link is off). Run gains nothing new beyond `trigger:"mail"` (Run `trigger` enum grows by `mail`).
- Web: the agent page and editor show the address with a copy button and the mailbox status; Runs filter gains
  "Mail". MCP: nothing new (agents already answer by finishing the turn).

## Visible and ping modes, Continue (contract 1.5, additive)

Until now the runner finished `visible` and `ping` runs as failed ("mode not supported by this runner yet"). 1.5 runs
them. Fresh mode, agent turns and everything else stay as they are.

**Visible.** The runner starts the agent's interactive CLI in a new tmux session `pb-<run id>` (default tmux server
of the runner's user, so Idlebeat finds it by itself) in the run's folder, with the same PATH as fresh runs (agent-jail
shims first) and the run header + prompt as the first message:
- claude: `claude --session-id <new uuid> [--model …] "<prompt>"` (the uuid is the run's `session_id` from the start);
  codex: `codex [-m …] "<prompt>"`; opencode: `opencode [-m …] --prompt "<prompt>"`; agy: `agy "<prompt>"`; gemini:
  `gemini -i "<prompt>"`. Tools/MCP settings as for fresh runs where the CLI takes them on the command line.
- **When it's done:** the agent process exits, or it goes **idle**: after at least one change of the pane since the
  start, the pane's visible text stays the same and the CLI's processes use < 2 % CPU for `idle_s` (90 s). For Claude
  the runner may use `~/.claude/sessions/<pid>.json` `status` (`idle` = done, anything else but busy = waiting) instead,
  like Idlebeat does. A pane that shows a waiting prompt (`status` other / a question the CLI asks) ends the run as
  `needs_you` with the last screen as the question.
- **Result:** the agent's last answer from its own transcript when the runner can find it (Claude: the session file of
  that uuid; Codex: the newest rollout file started after the run began; others: the last 80 lines of the pane,
  ANSI stripped). Events: one `log` event per 15 s with the new pane lines while it runs.
- The tmux session **stays open** after a done/needs_you finish for `keep_min` (60) minutes so I can attach and steer,
  then it's killed. Stop, the time limit and a lost lease kill it at once. A visible run's `session_id` is set, so
  Reply and Continue work.

**Ping.** Task field `ping_target:s` (TaskInput too; required when `mode` is `ping`): the tmux session name (or
`session:window.pane`) of an agent session that is already running. The runner checks the target exists and that its
agent runs **inside agent-jail** (a `bwrap`/agent-jail process above the CLI in the pane's process tree); otherwise
the run fails with "<target> isn't running" / "<target> isn't sandboxed; PingBuddy only types into sandboxed sessions".
It pastes the prompt into the pane (`tmux load-buffer` + `paste-buffer -p` + Enter), then waits and finishes as in
visible mode (result = the answer that followed, from the transcript when it can tell, else the new pane lines). The
session is never killed by PingBuddy; Stop sends Escape once.

**Runner heartbeat.** `POST /runner/heartbeat` gains `sessions:[{target, agent, cwd, sandboxed:b, since}]`: the tmux
panes whose foreground process is a known agent CLI (at most 50). `Runner` gains `sessions` (same list) so the
task editor can offer them as ping targets.

**Continue.** `POST /runs/{id}/continue {text?:s}` → Run (full keys/owner; the run must have a `session_id` and be
finished): a new run with `mode:"visible"`, `trigger:"continue"`, `parent_run_id` = id, same task/agent/folder/CLI,
that resumes the conversation in tmux (`claude --resume <id>`, `codex resume <id>`, `opencode --session <id>`;
CLIs without resume → 400 "This agent can't reopen a conversation") with `text` as the first message when given.
MCP `continue_run(run, text?)`. Run `trigger` gains `continue`.

**Web.** Task editor: a mode picker (Fresh / Visible / Ping) with a one-line explanation each; Ping shows a target
picker from the runners' `sessions` (sandboxed ones only, others greyed out with the reason). Run page of a visible or
ping run: "Watch it live" box with the attach command `ssh -t <runner host> tmux attach -t pb-<id>` and a copy
button (the host shown is the runner's name; no addresses are stored), plus **Continue** on finished runs that have a
session. The live log keeps working.

**Tests** run the tmux parts against a fake CLI (a small script that prints, waits, asks, exits) in a real tmux
server with its own socket (`tmux -L pingbuddy-test`); skip them when tmux isn't installed.

## Time ranges and `changes` (additive; see `docs/CHANGES.md`)

- `GET /api/v1/tasks`, `GET /api/v1/runs`, `GET /api/v1/agents`, `GET /api/v1/pings` and their MCP tools (`list_tasks`,
  `list_runs`, `list_agents`, `list_pings`) accept optional `from`, `to` and `by` (`created` or `updated`) using
  `PINGBUDDY_TZ` (default `UTC`). Without them, every response stays byte-for-byte identical.
- `GET /api/v1/changes?from=&to=&kinds=&actor=&limit=50&cursor=` (read/full keys and sessions; runner keys 403) and MCP
  read tool `changes(from?, to?, kinds?, actor?, limit?, cursor?)` return `{changes: Change[], next_cursor: s|null}`
  with `at` in `PINGBUDDY_TZ`.
- Kinds cover `pingbuddy.task.*`, `pingbuddy.agent.*`, `pingbuddy.run.finished`/`.failed` (and manual run actions),
  `pingbuddy.ping.sent`/`.held`/`.failed`, and `pingbuddy.settings.updated`. Run and ping changes never include prompt,
  result, question, reply, input, message or error text. Deleted tasks and agents stay in `changes` for 30 days.
