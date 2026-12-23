# Security notes

This fork fixes the following issues, found in [xperiments-in/xtouch](https://github.com/xperiments-in/xtouch) at `0df0a8a`.

| Issue | Fix |
|---|---|
| A real WiFi password, printer access code, printer serial number and LAN IP were committed in a comment in `src/xtouch/config.h`. | The comment now holds placeholders. Git history still contains the values, so treat them as compromised. |
| MQTT used TLS without checking the server (`setInsecure()`). Anyone on the LAN could impersonate the printer, capture the access code and inject reports. | The printer certificate must chain to Bambu Lab's CAs (`BBL CA`, `BBL CA2 RSA`, `BBL CA2 ECC`) and name the printer serial. `"insecureTls": true` in the `mqtt` section of `xtouch.json` turns the check off. |
| Printer reports were copied with `strcpy` into fixed-size fields. Job names of 32 bytes or more overflowed them, and non-string values crashed the screen. | Bounded copies (`src/xtouch/safecopy.h`). |
| The MQTT receive buffer used 16-bit sizes. A 65,408-byte message wrapped the size and overflowed the heap. The buffer was not NUL-terminated. | `size_t` sizes, a 32 KB limit, oversized messages are dropped, and the buffer is always NUL-terminated. |
| PubSubClient 2.8 `memmove`s by a topic length taken unchecked from the packet. | Replaced with pubsubclient3 v3.3.2, which checks it. |
| The WiFi password and access code stayed in plaintext in `/xtouch.json` on the SD card. ESP-IDF also stored the WiFi passphrase in its own flash area. | After a successful connection, each secret moves into NVS (namespace `xtouch`) and is removed from `xtouch.json`. The file is overwritten in place and read back before the secret counts as removed. ESP-IDF no longer persists the WiFi credentials. |
| Firmware updates were unsigned: the MD5 came from the same server as the firmware, and any `/firmware.bin` on the SD card was flashed at boot. Failed downloads were reported as successful, and `Content-Length: 0` divided by zero. | Manifests carry a SHA-256 and an ECDSA P-256 signature over `xtouch-fw-v1:<version>:<sha256>`. OTA and SD updates are rejected unless the signature verifies with the key in `src/xtouch/ota-key.h` and the flashed bytes match the signed hash. CI signs releases in a separate job from the build, with a key that only runs for `v*` tags can read. |
| Missing keys in `xtouch.json` crashed the screen, and values were copied without length checks. | Every field is checked for presence and length, and the screen says whether the file is missing, invalid or lacks secrets. |
| Every screen connected with the same MQTT client ID, so screens disconnected each other. | A random client ID per connection. |
| The legacy `xtouch28/` Chrome extension read all cookies and posted the cloud token and WiFi password over HTTP. | Removed. |
| The platform and libraries were unpinned, every build re-downloaded and rewrote tracked error tables, and every package install pip-installed esptool's Python dependencies by version range. | PlatformIO Core and its Python dependencies (`requirements.txt`), the platform, toolchain, framework, tools and libraries (`platformio.ini`, `platformio-lock.json`), esptool's Python dependencies and CI's actions are pinned by exact version and by SHA-256 or git commit. CI checks every PlatformIO package against the lock before PlatformIO loads it and fails on anything unlocked. The error tables refresh only with `XTOUCH_REFRESH_ERRORS=1`. |

## Limits

- Secrets in NVS are plaintext in the ESP32's internal flash, because flash encryption is not enabled. Anyone with USB access can read them with `esptool.py read_flash`.
- OTA updates come from this fork's GitHub releases (`src/xtouch/paths.h`). Their TLS connections trust only the roots in `src/xtouch/ota-certs.h`; the signature, not TLS, authenticates updates. If GitHub moves to a CA outside that list, boot shows "Failed to download update" until a release with updated roots is installed from the SD card (see [Standard Firmware Update](../Readme.md#standard-firmware-update)). Forks must change both `paths.h` and `ota-key.h`.
- If one `xtouch.json` is shared between several screens, the first screen removes the secrets from it. The other screens need a fresh copy.
- Serial debug logging stays on. It needs physical access and never prints `pwd` or `accessCode`.
- The GitHub-hosted runner image (`ubuntu-24.04`) is pinned by name only, and so is what it provides: the Python 3.12 patch release, gcc for the host tests, git, OpenSSL and the GitHub CLI. Git libraries are pinned by commit, which git hashes with SHA-1.
- Dependabot updates the actions and the Python packages in `requirements.txt`. It does not support PlatformIO and does not see the Python packages esptool needs, which `platformio-lock.json` locks: newer releases of those are only reported, in an issue that the weekly Dependencies workflow keeps up to date, and someone has to update the pins and the lock.
