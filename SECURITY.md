# Security policy

If you find a security problem in Panoptes itself (for example a way for a malicious website or
search result to run code, read local files or steal stored API keys and cookies), please report it
privately through GitHub: open the **Security** tab of this repository and choose
**Report a vulnerability**.

Please don't open a public issue for security problems. We'll acknowledge the report, work on a fix
and credit you in the release notes if you'd like.

## Antivirus warnings

Panoptes must never download, run or spread malware, so:

- **Releases are scanned.** Every download is scanned with Microsoft Defender (Windows build) and ClamAV (all
  builds) before it is published, and a detection stops the release. `SHA256SUMS.txt` in each release lists the
  checksums of the files that were scanned.
- **No self-extracting executables.** `Panoptes.exe` and `panoptes-cli.exe` are small launchers compiled from
  `packaging/*.cs`; they start the Python runtime next to them. There is no PyInstaller-style packed binary, the
  kind antivirus engines often flag as a trojan.
- **Nothing is downloaded behind your back.** Add-ons (the Panoptes browser, GeoCLIP, Tor, ExifTool) are
  installed only when you choose them in Settings > Components or `panoptes components install`. They come over
  HTTPS from their publishers, are checked against the publisher's SHA-256 where one is published (Tor,
  ExifTool), and on Windows are scanned with Microsoft Defender before installation. A flagged download is
  deleted, never installed.
- **Nothing is concealed.** The local browser is an ordinary window, minimized on the taskbar. Panoptes never
  injects extensions into a browser you installed and never re-enables browser switches that vendors removed
  because malware abused them.

If your antivirus flags a file from an official download, don't restore it. Delete it, download again from the
GitHub releases page or panoptes.terrint.com, check the checksum, and open an issue with the detection name. If
the official file is still flagged, it will be checked and, if it is a false positive, submitted to the vendor
(for Microsoft: https://www.microsoft.com/wdsi/filesubmission).

## Not security issues

Reports about information Panoptes *finds* (for example "it found my old account") are not security
issues in Panoptes. Panoptes only shows what is already public. Remove the information at its source.
