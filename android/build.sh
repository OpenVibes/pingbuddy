#!/usr/bin/env bash
# Build the PingBuddy Android app.
#   ./build.sh test      JVM unit tests
#   ./build.sh debug     debug APK (test hooks on)  -> dist/PingBuddy-<ver>-debug.apk
#   ./build.sh release   tests + signed release APK -> dist/PingBuddy-<ver>.apk
# Reads JAVA_HOME (JDK 21), ANDROID_HOME and GRADLE from the environment, with the defaults below.
set -euo pipefail
cd "$(dirname "$0")"
export JAVA_HOME="${JAVA_HOME:-/opt/homebrew/opt/openjdk@21}"
[ -x "$JAVA_HOME/bin/java" ] || export JAVA_HOME="$HOME/.local/opt/jdk-21"
export ANDROID_HOME="${ANDROID_HOME:-$HOME/Library/Android/sdk}"
[ -d "$ANDROID_HOME" ] || export ANDROID_HOME="$HOME/Android/Sdk"
export ANDROID_SDK_ROOT="$ANDROID_HOME"          # AGP reads the SDK from the environment: no local.properties with a home path
export GRADLE_USER_HOME="${GRADLE_USER_HOME:-$HOME/.gradle}"
GRADLE="${GRADLE:-$HOME/.local/opt/gradle-8.11.1/bin/gradle}"

# The demo server the client tests talk to: made-up data in a temporary folder, stopped at the end.
demo() {
  local server="../.venv/bin/pingbuddy" log
  [ -x "$server" ] || { echo "no ../.venv: the tests that need a server are skipped"; return; }
  if curl -s -m 2 -o /dev/null localhost:8752; then echo "port 8752 is taken: stop what runs there first"; exit 1; fi
  log=$(mktemp)
  "$server" demo --port 8752 > "$log" 2>&1 &
  DEMO=$!
  trap 'kill $DEMO 2>/dev/null; wait $DEMO 2>/dev/null; rm -f "'"$log"'"' EXIT
  for _ in $(seq 50); do curl -s -m 1 -o /dev/null localhost:8752/api/v1/health && break; sleep 0.2; done
  export PINGBUDDY_DEMO=http://127.0.0.1:8752
}

VERSION=$(sed -n 's/.*versionName = "\(.*\)"/\1/p' app/build.gradle.kts)
mkdir -p dist
case "${1:-}" in
  test)    demo
           "$GRADLE" --no-daemon -q :app:testDebugUnitTest
           cat app/build/test-results/testDebugUnitTest/*.xml | awk -F'"' '/<testsuite /{t+=$4; s+=$6; f+=$8+$10} END{print t " tests, " f " failed, " s " skipped"}' ;;
  debug)   "$GRADLE" --no-daemon -q :app:assembleDebug
           cp app/build/outputs/apk/debug/app-debug.apk "dist/PingBuddy-$VERSION-debug.apk"
           echo "dist/PingBuddy-$VERSION-debug.apk" ;;
  release) [ -f keystore/keystore.properties ] || { echo "missing keystore/keystore.properties: run ./make-key.sh"; exit 1; }
           "$GRADLE" --no-daemon -q :app:testDebugUnitTest :app:assembleRelease
           cp app/build/outputs/apk/release/app-release.apk "dist/PingBuddy-$VERSION.apk"
           "$ANDROID_HOME/build-tools/35.0.0/apksigner" verify "dist/PingBuddy-$VERSION.apk"
           echo "dist/PingBuddy-$VERSION.apk" ;;
  *) echo "usage: $0 test|debug|release"; exit 2 ;;
esac
