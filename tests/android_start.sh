#!/usr/bin/env bash
# Runs inside the emulator job: the app must start its Python engine and show its page.
set -e
adb install -r DCS-Manuals.apk
adb shell appops set nl.dcsmanuals.collector MANAGE_EXTERNAL_STORAGE allow
adb logcat -c
adb shell am start -W -n nl.dcsmanuals.collector/.MainActivity
for i in $(seq 40); do
  sleep 3
  adb shell uiautomator dump /sdcard/ui.xml > /dev/null 2>&1 || continue
  adb shell cat /sdcard/ui.xml > ui.xml
  if grep -q "F-16C Viper" ui.xml; then
    adb exec-out screencap -p > screen-1.png
    echo "The app shows its aircraft list"
    exit 0
  fi
done
adb exec-out screencap -p > screen-failed.png
adb logcat -d | grep -E "AndroidRuntime|python|chromium|dcsmanuals" | tail -80
exit 1
