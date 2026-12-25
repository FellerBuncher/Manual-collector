# Windsock

An Android app for drone pilots, for phone and tablet. It looks at where you are and tells you whether you can fly there now.

| Screen | What it shows |
|---|---|
| **Now** | One verdict with the reasons, wind and gusts against your drone's limit, wind at 10, 80 and 120 m, sunrise and sunset, the best time to fly. The wind dial turns with the device's compass |
| **Map** | Official zones, hazards and film spots, with your GPS position and the way you face. Tap anywhere to check that place |
| **Rules** | The rules for your drone class in this country, and the local ones: zones, nature areas, municipality, landowner |
| **Film** | Film spots within 10 km with a tip for the shot and the evening light, plus your own saved spots |
| **Pilot** | What to have with you, what to think about, and a pre-flight checklist |

**Windsock advises; it does not clear a flight.** The pilot stays responsible. What the app cannot check, it shows as "not checked", never as fine.

## Install

Download `Windsock.apk` from the latest release and open it on the device (Android 8 or newer). Android asks permission to
install apps from outside the Play Store. Then choose your drone, and check the class label on the drone itself.

## Updates

The app looks for a new release twice a day and when you open it. The first update asks you to confirm. After that, Android 12
and newer install updates while the app is off screen. Older versions keep asking.

## What it covers

| | Rules | Official zones in the app |
|---|---|---|
| Netherlands | yes | yes, from the ministry's own zone file |
| United States | yes | controlled airspace (FAA facility maps); no temporary restrictions |
| United Kingdom | yes | no, links to the CAA |
| Other EU countries, Iceland, Liechtenstein, Norway, Switzerland | EU rules | no, links to the national map or authority |
| Elsewhere | no | no; wind, hazards and film spots still work |

Municipal bylaws are not in any database, so the app names the municipality and opens a search for its drone rules.

## Release a new version

Raise the number in `version.txt` on `main`. The build tests the app, signs it and publishes the release.

This needs a signing key once, in **Settings > Secrets and variables > Actions**: `ANDROID_KEYSTORE_BASE64` (a PKCS12 file as
base64) and `ANDROID_KEYSTORE_PASSWORD`. Without them nothing is released. Keep the key safe: with another key, the app must be
uninstalled before it can be updated. The repository must be public, because the app downloads its updates without signing in.

To make a key, open PowerShell on Windows and run this. It copies the base64 text to the clipboard.

```powershell
$pw = Read-Host "Choose a password" -AsSecureString
$file = "$HOME\Windsock-key.pfx"
$cert = New-SelfSignedCertificate -Type Custom -Subject "CN=Windsock" -KeyAlgorithm RSA -KeyLength 3072 -KeyExportPolicy Exportable -NotAfter (Get-Date).AddYears(30) -CertStoreLocation Cert:\CurrentUser\My
Export-PfxCertificate -Cert $cert -FilePath $file -Password $pw
Remove-Item "Cert:\CurrentUser\My\$($cert.Thumbprint)"
[Convert]::ToBase64String([IO.File]::ReadAllBytes($file)) | Set-Clipboard
```

## Privacy

There is no account and no server of ours. To get an answer, the app sends the place you check to the services below, rounded to
between 10 m and 1 km. Drone, settings and spots stay on the device (Android may include them in your own backup).

## Sources

[Open-Meteo](https://open-meteo.com/) (weather, CC BY 4.0, free for non-commercial use), [OpenStreetMap](https://www.openstreetmap.org/copyright)
contributors (map, hazards, spots, places, through Overpass and Nominatim), NOAA SWPC (K-index), the Dutch Ministry of Infrastructure
(zones), FAA (facility maps), [Leaflet](https://leafletjs.com/) (map view). These are free public services with limits: fine for
personal use, but a widely used app needs its own.

## Development

The app is a page in `app/src/main/assets` with a small Android shell around it. `npm test` checks the logic, `node tests/ui.mjs`
drives the page in a browser (needs Playwright), and `node tests/live.mjs` asks the real services.
