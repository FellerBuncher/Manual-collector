# DCS Manual Collector

Collects manuals for your DCS World modules in one tidy library, and lets you read them.
It runs on Windows and, with a reduced set of functions, on Android tablets.

| | Windows | Android |
|---|---|---|
| Official manuals from your DCS installation | yes | no DCS there |
| Official manuals from the DCS website, also for modules you do not own | yes | yes |
| Chuck's Guides | yes | yes |
| Kneeboards (DCS User Files, GitHub, your own, and those inside modules) | yes | no |
| Reader that resumes where you left off, with bookmarks across all manuals | yes | yes |

## Windows

1. Download `DCS-Manual-Collector.exe` from the
   [latest release](https://github.com/FellerBuncher/Manual-collector/releases/latest) and put it in a folder of its own.
2. Double-click it. Nothing else has to be installed. The exe is not signed, so Windows
   may warn the first time: choose *More info*, then *Run anyway*.
3. **Modules**: DCS is found automatically (standalone and Steam). Installed modules are ticked; tick
   others to get their documents too.
4. **Sources & options**: choose sources, languages, folder arrangement and what to do with existing files.
5. Choose the destination, press **Find documents**, untick what you do not want, press **Collect**.

The result:

```
DCS Library/
  index.html
  F-16C Viper/
    Official Manuals/
    Chuck's Guides/
    Kneeboards/<one folder per pack>/
  _General DCS/Official Manuals/
```

Run it again whenever you like: only new and changed files are fetched.

## Android

Download `DCS-Manuals.apk` from the
[latest release](https://github.com/FellerBuncher/Manual-collector/releases/latest) and open it on the tablet (Android 7 or
newer). Android asks permission to install apps from outside the Play Store. If an older tablet says the app is not
compatible, use `DCS-Manuals-32bit.apk` instead.

- The app asks for *access to all files*, because the library can be in any folder you choose.
- **SD card**: on Android 11 and newer the library goes on the SD card when there is one. A library that is already on
  the tablet stays there; choose *Options > Change folder > SD card* to switch. Older Android versions do not let apps
  write freely to SD cards, so there the library stays on the tablet.
- Keep the app on screen while it downloads; Android pauses apps in the background.
- Newer versions install over older ones once the repository has a signing key (below). Without one, every build
  has a temporary signature and the old app must be uninstalled first. The library folder, with your
  bookmarks, is not removed.

### Signing key (once)

1. Open PowerShell on Windows and run this. It asks for a password, and copies the key to the clipboard.

   ```powershell
   $pw = Read-Host "Choose a password" -AsSecureString
   $file = "$HOME\DCS-Manuals-key.pfx"
   $cert = New-SelfSignedCertificate -Type Custom -Subject "CN=DCS Manuals" -KeyAlgorithm RSA -KeyLength 3072 -KeyExportPolicy Exportable -NotAfter (Get-Date).AddYears(30) -CertStoreLocation Cert:\CurrentUser\My
   Export-PfxCertificate -Cert $cert -FilePath $file -Password $pw
   Remove-Item "Cert:\CurrentUser\My\$($cert.Thumbprint)"
   [Convert]::ToBase64String([IO.File]::ReadAllBytes($file)) | Set-Clipboard
   ```

2. On GitHub, open the repository's **Settings > Secrets and variables > Actions** and add two repository secrets:
   `ANDROID_KEYSTORE_BASE64` (paste the clipboard) and `ANDROID_KEYSTORE_PASSWORD` (the password).
3. Keep `DCS-Manuals-key.pfx` and the password somewhere safe, and never put them in the repository.
   With a different key, the app has to be uninstalled before it can be updated.

## Reading

Your place in each manual and all bookmarks are kept in `.reading.json` inside the library folder. Copy or
sync that folder between PC and tablet and they come along. Read on one device at a time: when both
change the file between syncs, the sync program decides which one wins.

Shortcuts on Windows: `Ctrl+D` bookmark, `Ctrl+F` search, `Alt+Left` back, `Ctrl` with `+`/`-` zoom.

## Which modules

All DCS aircraft and helicopters, plus **Supercarrier**, **NS 430** and **Combined Arms**. The DCS website does not list the
manual of Combined Arms, so without an installation it comes from the module's Steam store page.

## New and updated manuals

Once a day, at startup or while the tool is open, it looks at Chuck's Guides and the DCS website for the aircraft you
ticked or have in your library. When something is new or updated, the **Library** page says so, with buttons to download
it, look at the list first, or dismiss it. Nothing is downloaded by itself. It also mentions a first Chuck's Guide for an
aircraft you do not have. **Check for new manuals** on the Library page checks at once; the options change the automatic
check to weekly or off. Kneeboards are not part of this check.

## Deleting manuals

In the **Library**, choose **Delete** at a manual, or **Delete all** for an aircraft (on Windows: select documents or an
aircraft and press **Delete...**). Windows moves them to the Recycle Bin; on Android they are gone at once. Unticking an
aircraft only skips it at the next search and deletes nothing. Bookmarks in a deleted manual return when you collect it
again.

## Updates

Both tools look for a new release on GitHub at startup and show an **Update** button when there is one. The Windows
tool replaces and restarts itself; Android asks you to confirm the installation. A download is only used when it
matches the checksum GitHub publishes. You can switch the check off in the options.

## Good to know

- Only pages and documents are unpacked from kneeboard archives. `.7z` and `.rar` files need the `tar` of a
  recent Windows 11, or [7-Zip](https://www.7-zip.org/); without either they are saved as they are.
- A kneeboard that has no direct download gets a shortcut to its web page instead.
- GitHub allows a limited number of searches per hour without an account.
- The documents belong to their authors. Keep your library for personal use.

## Making a release

Raise `__version__` in `manual_collector/__init__.py` and merge to `main`. GitHub tests and builds both tools and
publishes them. Without the Android signing key only the Windows program is published; after adding the key, re-run
all jobs of the last run on `main` to add the Android app.

## Development

`python -m manual_collector` starts the tool; `python -m pytest` runs the tests (needs `pytest` and `requests`).
The search and download engine has no user interface code: `gui.py` and `reader.py` are the Windows
window, `webapp.py` with `assets/mobile.html` is the interface inside the Android app (`android/`).

Built with Qt for Python (LGPL 3), PDF.js by Mozilla (Apache License 2.0, included in `assets/pdfjs`),
Chaquopy (MIT) and Requests (Apache License 2.0).

This is a fan project, not connected to Eagle Dynamics or to Chuck's Guides.

## License

Free to use, but not to change: see [LICENSE](LICENSE). Parts made by others keep their own licences.
