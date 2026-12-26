# Launch

- **Description:** Runs your coding agents on a schedule, on your own computer, and rings only when one has a question.
- **Website:** `https://pingbuddy.servewell.site/`
- **Topics:** `self-hosted`, `ai-agents`, `scheduler`, `cron`, `mcp`, `claude-code`, `codex`, `webhooks`, `fastapi`, `sqlite`, `android`, `homelab`
- **Release files the page links to, with exactly these names:** `PingBuddy-android.apk` (from `android/`, `./build.sh release`) and `PingBuddy_demo.mp4` (about 30 seconds). Attach both before the page goes live.

## First release: `v0.1.0`, "PingBuddy 0.1.0"

> The first public version. You write a task once: what to do, which agent, which folder and when. PingBuddy starts the agent at that minute on your own computer and tells you when there is something to tell.
>
> - **Read this first:** agents run unattended with their permission prompts off. PingBuddy brings no sandbox; you need your own
> - Schedules in plain words, webhooks, time limits, retries, one catch-up run after an outage
> - Claude Code, Codex, Gemini CLI, OpenCode and agy; MCP and REST; a web app; an Android app that rings for questions
> - Needs Docker Compose 2.24 on Linux and a private network such as Tailscale. Plain HTTP
> - Try it first without Docker or agents: `pingbuddy demo`
