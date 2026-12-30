# Blink

Send photos, videos, files, text and links between devices on the same hotspot or Wi-Fi. Scan a QR code, approve the device once, and send. The device that scans only needs a browser.

## PC and phone (Windows)
1. Install Python from python.org and tick "Add python.exe to PATH".
2. Keep `pc/blink.pyw` and `pc/qrcode.min.js` in the same folder.
3. Put the PC and phone on the same network, then double-click `blink.pyw`.
4. Scan the code with the phone's camera and click **Allow** on the PC.

To make a standalone `Blink.exe`, run `pc/build.bat`.

## Phone to phone (Android hosts)
1. Install `Blink.apk` from Releases and allow access to files.
2. Put both phones on one hotspot.
3. Scan the code with the other phone and tap **Allow**.

Received files are saved in the `Downloads/Blink` folder.

## Good to know
- Transfers use plain HTTP. Only use Blink on a network you trust.
- Approved devices can see the same list of files sent to them.
- Interrupted transfers do not resume.
