# PingBuddy for Android

Your agents, on the clock, from your pocket: a question rings, and one tap answers it. Kotlin and Jetpack Compose, Android 10
and up, id `com.openvibes.pingbuddy`, dark like the web app. It talks to your own PingBuddy server and to nothing else.

## Build

    ./build.sh test      # all tests; prints how many ran, failed and were skipped
    ./build.sh debug     # dist/PingBuddy-0.1.0-debug.apk
    ./build.sh release   # tests, then a signed APK; needs ./make-key.sh once

JDK 21, Gradle 8.11.1 and the Android SDK (platform 35) are looked for in the usual places, see the top of `build.sh`.

`test` starts its own demo server on port 8752 from `../.venv` and stops it at the end. If the port is taken it says so and stops.
Without `../.venv` the tests that need a server are skipped. Pictures of every screen end up in `app/build/shots/`.

## Where things are

| Folder | What |
|---|---|
| `data/` | The copy of the server's data, the outbox, sending and fetching, the encrypted token |
| `logic/` | Rules without Android: what rings, answers in a question, unsent changes over the copy, times, Markdown, the task form |
| `service/` | Notifications and their buttons, the 15-minute look, "Stay connected" (off by default), the Quick Settings tile |
| `ui/`, `widget/` | Pages, the share target, the home screen widget |

## How it behaves

- **Notifications** come from your server: a look every 15 minutes, or a held connection with "Stay connected". No push service.
  *Needs you* rings and has the answers a question offers, plus Reply. *Failed* and *Finished* are silent and follow each task's own
  "Tell me" rule. A question answered elsewhere disappears at the next look.
- **Offline** the last known state stays readable with its age, and so does every run that was opened once. Answers, messages, Stop and
  Pause wait and go out by themselves. What starts an agent (Run now, Retry, Continue, Resume) goes out only within ten minutes;
  after that the app asks "Run it now?" first.
- **Nothing is done twice.** The server has no operation ids, so before a send that starts a run the app writes down the newest run
  there is. If the answer gets lost it looks for its own run after that one before it sends again (`logic/Acts.kt`, `data/Sync.kt`).
- **Choices** are read out of the question's words (`logic/Choices.kt`): a numbered list, yes or no, "Shall I A, or B?".
  When in doubt there is only Reply.
- Making agents, runners, ping rules and quiet hours are set in the web app. Saving a task needs a connection; what you typed is kept.

## Test hooks (debug build only)

    adb shell am start -n com.openvibes.pingbuddy/.MainActivity \
      --es pb_server http://10.0.2.2:8752 --es pb_email demo@example.com --es pb_password demo-password-1 --es pb_screen tasks

- `pb_server`, `pb_email`, `pb_password`: sign in, if nobody is signed in yet.
- `pb_screen`: `today`, `agents`, `tasks`, `runs`, `settings`, `trash`, `waiting`, `run:<id>`, `task:<id>`, `task:new` or `agent:<id>`.
- `pb_ring`: the id of a run on Today; shows its notification now.

The release build ignores all of them.

## What the phone needs to allow

1. **Notifications.** Asked right after signing in. Settings, "Notifications on this phone", says whether questions can ring.
2. **Battery: unrestricted**, on phones that stop apps in the background (Xiaomi, Oppo, Vivo, OnePlus, Samsung's "sleeping apps").
   After "Force stop" nothing rings until the app is opened again.
3. The phone must be on the server's private network.

## Ten minutes on an emulator or a phone

The tests can't show these. Start `PINGBUDDY_DEMO_TICK=1 ../.venv/bin/pingbuddy demo --port 8752`, install the debug APK and sign in with
the hook above. With `TICK` a made-up runner plays runs, so Run now really goes through its states.

1. **Permission.** Right after signing in it asks "May it ring when an agent needs you?". Allow.
2. **A question.** `--es pb_ring` with the id of the "Post ideas" run under Needs you. It rings and vibrates, shows both answers and Reply.
   Lock the phone: a tap on an answer asks for the lock first. Then it says "Sent." and goes; the web app shows a queued reply.
3. **Reply** by typing in the notification, with airplane mode on: "It goes out when your server can be reached". Airplane mode off: sent within a minute, once.
4. **Live.** Run now on "Morning brief", open the run: the lines come in while you watch, and it follows the end until you scroll up. Stop works.
5. **Stay connected** on, app swiped away, Run now from the web app on "Weekly cleanup": the result comes at once, silently. The service's own notification is in the silent part of the shade.
6. **Fifteen minutes** without Stay connected: sign in, press home, let a question come up, wait. It rings within a quarter of an hour with the app closed. Forcing the job with `cmd jobscheduler run` proves nothing: WorkManager puts a run that comes too early back in line. `adb shell dumpsys jobscheduler | grep pingbuddy` right after the first sign-in must show the `SyncWorker` job.
7. **Ten minutes.** Airplane mode, Run now, wait eleven minutes, airplane mode off: a silent "Run “…” now?" with Run now and No; nothing starts by itself.
8. **Tile** "Pause all": pauses on the lock screen, asks to unlock before it resumes. The web app shows the banner.
9. **Widget** "Your agents now": follows a change in the app, scrolls, and a tap on a row opens that run or task.
10. **Share** a text from the browser: New task opens with it as the prompt, also when the app was closed or signed out.
11. **Killed in the middle.** Type half a prompt, go home, `adb shell am kill com.openvibes.pingbuddy`, open: the words are there. Restart the phone: a new question still rings.
12. **Look.** Icon round, square and themed; the keyboard doesn't cover the reply field or Save; back closes sheets, then pages, then goes to Today, then leaves; TalkBack reads a question card in order and the line at the bottom; font size at its largest.
