#!/usr/bin/env bash
# Headless Kodi for checking Granary in a real Kodi (Linux, run as root).
#
#   tools/kodi-test.sh                    # install (first time), start Kodi with Granary linked in
#   tools/kodi-test.sh rpc Method '{...}' # a JSON-RPC call, e.g. rpc Player.GetActivePlayers
#   tools/kodi-test.sh signin             # sign Granary in to the Silo test server (tester)
#                                         # (state only: Granary's "Server address" setting is
#                                         # still asked the first time Sign in is opened; answer
#                                         # with rpc Input.SendText '{"text":"http://localhost:8080","done":true}')
#   tools/kodi-test.sh stop
#
# Kodi runs under xvfb with its web server (JSON-RPC) on localhost:8085 and a
# PulseAudio null sink, so its clock follows real time. Granary is a symlink to
# this checkout: restart Kodi (run the script again) to load changed code.
# Screenshots (Input.ExecuteAction {"action":"screenshot"}) go to $SHOTS.
# Kodi's log: /root/.kodi/temp/kodi.log.
set -euo pipefail

HERE=$(cd "$(dirname "$0")/.." && pwd)
K=/root/.kodi
SHOTS=${SHOTS:-/var/tmp/granary-kodi-shots}
PORT=8085

rpc() {
  curl -s -m 30 -H 'Content-Type: application/json' \
    -d "{\"jsonrpc\":\"2.0\",\"id\":1,\"method\":\"$1\",\"params\":${2:-{\}}}" http://localhost:$PORT/jsonrpc
  echo
}

stop_kodi() {
  pkill -x kodi.bin 2>/dev/null || true
  for _ in $(seq 20); do pgrep -x kodi.bin >/dev/null || return 0; sleep 1; done
}

case "${1:-}" in
  rpc) shift; rpc "$@"; exit 0 ;;
  stop) stop_kodi; exit 0 ;;
  signin)
    python3 - "$HERE" <<'EOF'
import sys
sys.path.insert(0, sys.argv[1] + "/plugin.video.granary/resources/lib")
from granary import api
c = api.SiloClient(api.State("/root/.kodi/userdata/addon_data/plugin.video.granary/state.json"), device_name="Kodi test")
c.state.update(server_url="http://localhost:8080")
c.login("tester", "Granary-Test-2026!")
p = c.profiles()[0]
c.select_profile(p)
print("signed in as tester, profile", p["name"])
EOF
    exit 0 ;;
esac

command -v kodi >/dev/null || { apt-get update -q >/dev/null; DEBIAN_FRONTEND=noninteractive apt-get install -y -q kodi pulseaudio xvfb >/dev/null; }

mkdir -p "$K/userdata" "$K/addons" "$SHOTS"
ln -sfn "$HERE/plugin.video.granary" "$K/addons/plugin.video.granary"
if [ ! -f "$K/userdata/guisettings.xml" ]; then
  cat > "$K/userdata/guisettings.xml" <<EOF
<settings version="2">
    <setting id="services.webserver">true</setting>
    <setting id="services.webserverport">$PORT</setting>
    <setting id="services.webserverauthentication">false</setting>
    <setting id="addons.unknownsources">true</setting>
</settings>
EOF
  echo '<advancedsettings version="1.0"><loglevel>1</loglevel></advancedsettings>' > "$K/userdata/advancedsettings.xml"
fi

pulseaudio --check 2>/dev/null || pulseaudio -D --exit-idle-time=-1 2>/dev/null || true
pactl load-module module-null-sink sink_name=null >/dev/null 2>&1 || true
pactl set-default-sink null 2>/dev/null || true

stop_kodi
sleep 3      # let the old web server release its port
nohup xvfb-run -a -s "-screen 0 1280x720x24" kodi --standalone > /var/tmp/granary-kodi.out 2>&1 &
for _ in $(seq 60); do
  if rpc JSONRPC.Ping | grep -q pong; then
    # A Granary linked in for the first time starts disabled; Kodi's menus
    # only see it enabled after a restart.
    if rpc Addons.GetAddonDetails '{"addonid":"plugin.video.granary","properties":["enabled"]}' | grep -q '"enabled":false'; then
      rpc Addons.SetAddonEnabled '{"addonid":"plugin.video.granary","enabled":true}' >/dev/null
      echo "Granary enabled; restarting Kodi once"
      exec "$0"
    fi
    rpc Settings.SetSettingValue "{\"setting\":\"debug.screenshotpath\",\"value\":\"$SHOTS/\"}" >/dev/null
    echo "Kodi ready: JSON-RPC on http://localhost:$PORT/jsonrpc, screenshots in $SHOTS"
    exit 0
  fi
  sleep 2
done
echo "Kodi did not answer; see /var/tmp/granary-kodi.out and $K/temp/kodi.log" >&2
exit 1
