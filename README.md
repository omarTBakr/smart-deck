# Nokia Deck

Turn your old Android phone into a smart deck for your Linux laptop: launch apps, open sites and control media with one tap.

It works over USB or Wi-Fi, each phone has its own buttons, and nothing leaves your network. Made for GNOME. Not affiliated with Nokia; any phone with Android 8 or newer works.

## Install

Needs Fedora or another Linux with GNOME, and `adb`, `qrencode`, GTK 4 for Python and `wpctl`.

    bin/nokia-deck build-app      # the Android app, or download it (see below)
    bin/nokia-deck install        # the laptop service, started at every login
    nokia-deck pair               # then scan the two codes with the phone

To skip building, download `nokia-deck.apk` from the [latest release](https://github.com/omarTBakr/smart-deck/releases/latest) into a `dist/` folder here; the pairing page then offers it to your phone.

For a phone on USB with USB debugging on, `nokia-deck install-app` and `nokia-deck pair-usb` do it over the cable.

## Use

- **Plug the first phone in.** The app opens by itself.
- **Edit on the phone:** hold any button, then tap `+`, drag or `×`. Swipe to change page.
- **Edit on the laptop:** `nokia-deck edit`, or "Nokia Deck editor" in the app menu. Websites and folders are added here.

| Command | What it does |
|---|---|
| `nokia-deck status` | Shows the service, USB and Wi-Fi state |
| `nokia-deck install` / `uninstall` | Sets up / removes the login service; uninstall restores the phone's screen setting |
| `nokia-deck pair` | Shows the QR codes that add a phone |
| `nokia-deck phones` / `remove-phone ID` | Lists phones / ends one phone's access |
| `nokia-deck build-app` / `install-app` / `pair-usb` | Builds the app / puts it on the USB phone / pairs that phone again |
| `nokia-deck reset-pairing` | Makes new keys; every phone must pair again |

## Add another phone

Android 8 or newer, with an up-to-date Android System WebView.

1. Connect the phone to the laptop's hotspot or the same Wi-Fi.
2. Run `nokia-deck pair`, or choose **Add phone** in the editor.
3. Scan code 1 with the phone's camera to download the app, and allow the install.
4. Open the app, tap **Scan code** and scan code 2. It works once, for 2 minutes.

Each phone has its own buttons, starting as a copy of the first phone's.

## Build the app

`nokia-deck build-app` writes `dist/nokia-deck.apk`. The first run downloads a JDK and Google's Android build tools into `android/.tools/`; building means accepting the [Android SDK licence](https://developer.android.com/studio/terms). Raise `versionCode` in `android/AndroidManifest.xml` for each release.

**Back up `~/.config/nokia-deck/signing/`.** Updates must be signed with the same key.

## Without the cable

The deck uses Wi-Fi if the laptop's firewall admits TCP port 8770. For a phone on the laptop's own hotspot:

    sudo firewall-cmd --permanent --zone=nm-shared --add-port=8770/tcp
    sudo firewall-cmd --reload

Requests are signed, so other devices cannot press buttons, but the traffic is not encrypted.

## Notes

- Settings are in `~/.config/nokia-deck/`; each phone has a folder in `layouts/`, where `layout.backup.json` is the version before the last change.
- Needs the system `/usr/bin/python3` with GTK 4, `adb`, `wpctl` and `qrencode`. Without the app, the USB phone falls back to Chrome. `nokia-deck install-app` makes the connected phone the USB one; to change it, edit `serial` in `phone.json`.
- Logs: `journalctl --user -u nokia-deck`. Tests: `tests/run.sh`. Design: `software_engineering/`.

## License

MIT, see [LICENSE](LICENSE). The app includes [ZXing](https://github.com/zxing/zxing) (Apache 2.0) to read QR codes.
