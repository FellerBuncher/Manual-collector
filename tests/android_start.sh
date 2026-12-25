#!/usr/bin/env bash
# Runs inside the emulator job: the app must start its Python engine and show its page,
# then put its library on the SD card and remember the page of a manual read from there.
set -e
adb install -r DCS-Manuals.apk
adb shell appops set nl.dcsmanuals.collector MANAGE_EXTERNAL_STORAGE allow
adb logcat -c
adb shell am start -W -n nl.dcsmanuals.collector/.MainActivity

fail() {
  adb exec-out screencap -p > screen-failed.png
  # Warnings and errors only: every look at the screen adds a dozen harmless AndroidRuntime lines.
  adb logcat -d "*:W" | grep -E "AndroidRuntime|python|chromium|dcsmanuals|linker" | tail -80
  echo "FAILED: $1"
  exit 1
}

# Waits until the screen shows a text; leaves the screen's description in ui.xml.
shows() {
  for _ in $(seq "${2:-40}"); do
    adb shell uiautomator dump /sdcard/ui.xml > /dev/null 2>&1 && adb shell cat /sdcard/ui.xml > ui.xml \
      && grep -q "$1" ui.xml && return
    sleep 2
  done
  fail "the screen does not show: $1"
}

shows "F-16C Viper"
adb exec-out screencap -p > screen-1.png
echo "The app shows its aircraft list"

card="$(adb shell ls /storage | tr -d '\r' | grep -vE '^(emulated|self)$' | head -1)"
[ -n "$card" ] || fail "the emulator has no SD card"
library="/storage/$card/Documents/DCS Library"
manual="$library/UH-1H Huey/Official Manuals"
python3 - <<'E'
import zlib
kids = " ".join(f"{n} 0 R" for n in range(3, 8))
objects = ["<</Type/Catalog/Pages 2 0 R>>", f"<</Type/Pages/Kids[{kids}]/Count 5>>"]
objects += ["<</Type/Page/Parent 2 0 R/MediaBox[0 0 400 600]>>"] * 5
data, offsets = b"%PDF-1.4\n", []
for n, body in enumerate(objects, 1):
    offsets.append(len(data))
    data += f"{n} 0 obj{body}endobj\n".encode()
xref = len(data)
data += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
data += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
data += f"trailer<</Root 1 0 R/Size {len(objects) + 1}>>\nstartxref\n{xref}\n%%EOF".encode()
open("card-test.pdf", "wb").write(data)
E
adb shell am force-stop nl.dcsmanuals.collector
adb shell "mkdir -p '$manual'"
adb push card-test.pdf "/storage/$card/card-test.pdf"
adb shell "mv '/storage/$card/card-test.pdf' '$manual/card-test.pdf'"
adb shell am start -W -n nl.dcsmanuals.collector/.MainActivity
shows "card-test"
adb exec-out screencap -p > screen-2.png
echo "The app lists a manual from the SD card"

# Taps the first item in ui.xml that contains a text.
tap() {
  read -r x y < <(python3 - "$1" <<'E'
import re, sys
node = next(n for n in re.findall("<node [^>]*>", open("ui.xml").read()) if sys.argv[1] in n)
a, b, c, d = map(int, re.search(r'bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"', node).groups())
print((a + c) // 2, (b + d) // 2)
E
  )
  adb shell input tap "$x" "$y"
}

# With a manual in the library the app looks for new ones: this uses the internet through all of its Python parts.
shows "First check done\|No new or updated manuals\|Could not look for\|Stopped by an error"
grep -q "Stopped by an error" ui.xml && fail "the check for new manuals crashed"
adb exec-out screencap -p > screen-check.png
grep -o "First check done\|No new or updated manuals\|Could not look for[^\"]*" ui.xml | head -1

tap "card-test"
saved=
for _ in $(seq 20); do
  sleep 2
  if adb shell "cat '$library/.reading.json'" 2> /dev/null | grep -q card-test; then
    adb exec-out screencap -p > screen-3.png
    echo "The reading position is saved on the SD card"
    saved=yes
    break
  fi
done
[ -n "$saved" ] || fail "no reading position on the SD card"

adb shell input keyevent KEYCODE_BACK
shows 'text="Delete"'
tap 'text="Delete"'
shows "Yes, delete"
adb exec-out screencap -p > screen-4.png
tap "Yes, delete"
gone=
for _ in $(seq 20); do
  if adb shell "[ ! -e '/storage/$card/Documents/DCS Library/UH-1H Huey' ]"; then gone=yes; break; fi
  sleep 1
done
[ -n "$gone" ] || fail "the manual is still on the SD card"
echo "The manual is deleted from the SD card"
