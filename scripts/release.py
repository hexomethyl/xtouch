#!/usr/bin/env python3
"""Packages a PlatformIO build of xtouch for release and signs its firmware manifest.

    pio run -e esp32dev
    python3 scripts/release.py package
    python3 scripts/release.py sign --key KEY.pem --url https://.../firmware.bin

package writes dist/firmware.bin and the USB image dist/xtouch.web.<version>.bin. sign writes dist/firmware.json.
Screens install firmware.bin only if "sig" verifies with the public key in src/xtouch/ota-key.h over
"xtouch-fw-v1:<version>:<sha256>" (src/xtouch/ota-verify.h). package needs no key, so CI builds without it.
"""

import argparse
import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUILD_DIR = os.path.join(ROOT, ".pio", "build", "esp32dev")
DIST_DIR = os.path.join(ROOT, "dist")
SIGNATURE_DOMAIN = "xtouch-fw-v1"
# Same offsets as `pio run -t upload`. boot_app0.bin is not needed: esptool fills the gap with 0xFF,
# which erases otadata, so the bootloader starts app0.
USB_IMAGE_PARTS = (("0x1000", "bootloader.bin"), ("0x8000", "partitions.bin"), ("0x10000", "firmware.bin"))


def fail(message):
    sys.exit(f"release.py: {message}")


def run(command, what, stdin=None):
    try:
        result = subprocess.run(command, input=stdin, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except FileNotFoundError:
        fail(f"{command[0]} not found on PATH")
    if result.returncode != 0:
        sys.stderr.buffer.write(result.stdout + result.stderr)
        fail(f"{what} failed (exit code {result.returncode})")
    return result.stdout


def read_version():
    with open(os.path.join(ROOT, "version.json")) as f:
        version = str(json.load(f).get("version", ""))
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        fail(f"version.json: {version!r} is not MAJOR.MINOR.PATCH")
    return version


def digest(path, algorithm):
    h = hashlib.new(algorithm)
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def public_key_pem():
    with open(os.path.join(ROOT, "src", "xtouch", "ota-key.h")) as f:
        match = re.search(r"xtouch_ota_public_key\s*=\s*([^;]*);", f.read())
    if not match:
        fail("src/xtouch/ota-key.h: xtouch_ota_public_key not found")
    return "".join(re.findall(r'"([^"]*)"', match.group(1))).replace("\\n", "\n")


def package(_args):
    version = read_version()
    for _, name in USB_IMAGE_PARTS:
        if not os.path.isfile(os.path.join(BUILD_DIR, name)):
            fail(f".pio/build/esp32dev/{name} is missing; run `pio run -e esp32dev` first")
    shutil.rmtree(DIST_DIR, ignore_errors=True)
    os.makedirs(DIST_DIR)
    shutil.copyfile(os.path.join(BUILD_DIR, "firmware.bin"), os.path.join(DIST_DIR, "firmware.bin"))
    command = ["pio", "pkg", "exec", "--package", "platformio/tool-esptoolpy", "--",
               "esptool.py", "--chip", "esp32", "merge_bin",
               "-o", os.path.join(DIST_DIR, f"xtouch.web.{version}.bin"),
               "--flash_mode", "dio", "--flash_size", "4MB"]
    for offset, name in USB_IMAGE_PARTS:
        command += [offset, os.path.join(BUILD_DIR, name)]
    run(command, "esptool.py merge_bin")
    print(f"release.py: wrote dist/firmware.bin and dist/xtouch.web.{version}.bin")


def sign(args):
    if not args.url.startswith("https://"):
        fail("--url must be an https URL")
    version = read_version()
    firmware = os.path.join(DIST_DIR, "firmware.bin")
    manifest_path = os.path.join(DIST_DIR, "firmware.json")
    if not os.path.isfile(firmware):
        fail("dist/firmware.bin is missing; run `python3 scripts/release.py package` first")
    if os.path.exists(manifest_path):
        os.remove(manifest_path)
    sha256 = digest(firmware, "sha256")
    message = f"{SIGNATURE_DOMAIN}:{version}:{sha256}".encode()
    signature = run(["openssl", "dgst", "-sha256", "-sign", args.key], "openssl signing", message)
    with tempfile.TemporaryDirectory() as tmp:
        public_key = os.path.join(tmp, "ota-key.pem")
        signature_file = os.path.join(tmp, "firmware.sig")
        with open(public_key, "w") as f:
            f.write(public_key_pem())
        with open(signature_file, "wb") as f:
            f.write(signature)
        check = subprocess.run(["openssl", "dgst", "-sha256", "-verify", public_key, "-signature", signature_file],
                               input=message, capture_output=True)
    if check.returncode != 0:
        fail(f"the signature does not verify with src/xtouch/ota-key.h; {args.key} is not the key screens trust")
    manifest = {
        "version": version,
        "url": args.url,
        "md5": digest(firmware, "md5"),
        "sha256": sha256,
        "sig": base64.b64encode(signature).decode("ascii"),
    }
    with open(manifest_path, "w") as f:
        json.dump(manifest, f, indent=2)
        f.write("\n")
    print(f"release.py: wrote dist/firmware.json for {version}")


def main():
    parser = argparse.ArgumentParser(description="Package and sign xtouch releases.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("package", help="copy firmware.bin and build the USB image into dist/").set_defaults(run=package)
    sign_parser = commands.add_parser("sign", help="write the signed dist/firmware.json")
    sign_parser.add_argument("--key", required=True, help="ECDSA P-256 private key (PEM)")
    sign_parser.add_argument("--url", required=True, help="https URL screens download firmware.bin from")
    sign_parser.set_defaults(run=sign)
    args = parser.parse_args()
    args.run(args)


if __name__ == "__main__":
    main()
