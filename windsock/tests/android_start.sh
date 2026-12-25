#!/usr/bin/env bash
# Runs inside the emulator job: the app must start, find its location and show a result.
set -e
app=io.github.fellerbuncher.windsock
adb install -r Windsock.apk
adb shell pm grant $app android.permission.ACCESS_FINE_LOCATION
adb shell pm grant $app android.permission.ACCESS_COARSE_LOCATION
adb emu geo fix 5.1214 52.0907
adb logcat -c
adb shell am start -W -n $app/.MainActivity

shows() {
  for _ in $(seq 40); do
    adb emu geo fix 5.1214 52.0907 > /dev/null
    adb shell uiautomator dump /sdcard/ui.xml > /dev/null 2>&1 && adb shell cat /sdcard/ui.xml > ui.xml && grep -q "$1" ui.xml && return
    sleep 2
  done
  adb exec-out screencap -p > screen-failed.png
  adb logcat -d "*:W" | grep -E "AndroidRuntime|chromium|windsock" | tail -80
  echo "FAILED: the screen does not show: $1"
  exit 1
}

shows "Which drone do you fly"
adb exec-out screencap -p > screen-setup.png
# Fill in the two required numbers, then save.
tap() {
  read -r x y < <(python3 - "$1" <<'P'
import re, sys
node = next(n for n in re.findall("<node [^>]*>", open("ui.xml").read()) if re.search(sys.argv[1], n))
a, b, c, d = map(int, re.search(r'bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"', node).groups())
print((a + c) // 2, (b + d) // 2)
P
  )
  adb shell input tap "$x" "$y"
}
tap 'text="[^"]*weight|resource-id="s-grams"'; sleep 1; adb shell input text 249; adb shell input keyevent KEYCODE_TAB; adb shell input text 10
adb shell input keyevent KEYCODE_ENTER
shows "What we checked"
sleep 25
adb exec-out screencap -p > screen-now.png
adb logcat -d | grep -E "FATAL EXCEPTION|Uncaught" && { echo "FAILED: errors in the log"; exit 1; }
echo "The app starts and shows a result"
