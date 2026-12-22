import json
import subprocess
import os
import hashlib
import base64

Import("env")

env = DefaultEnvironment()

OTA_SIGNING_KEY_ENV = "XTOUCH_OTA_SIGNING_KEY"
OTA_SIGNATURE_DOMAIN = "xtouch-fw-v1"


def calculate_md5_and_size(file_path):
    # Create an MD5 hash object
    md5_hash = hashlib.md5()

    try:
        # Open the file in binary read mode
        with open(file_path, "rb") as file:
            # Read the file in chunks
            chunk_size = 4096  # You can adjust the chunk size as needed
            file_size = 0

            while True:
                chunk = file.read(chunk_size)
                if not chunk:
                    break
                md5_hash.update(chunk)
                file_size += len(chunk)

        # Get the hexadecimal representation of the MD5 hash
        md5_hex = md5_hash.hexdigest()

        return md5_hex, file_size

    except FileNotFoundError:
        print(f"File not found: {file_path}")
        return None, None


def delete_bin_files(directory):
    try:
        for filename in os.listdir(directory):
            if filename.endswith(".bin"):
                file_path = os.path.join(directory, filename)
                os.remove(file_path)
                print(f"Deleted: {file_path}")
        print("All .bin files deleted successfully.")
    except Exception as e:
        print(f"An error occurred: {str(e)}")


def post_build_increment_semver(json_file, bump_type="patch"):
    # Load the JSON from the file
    with open(json_file, 'r') as f:
        data = json.load(f)

    # Get the current version from the JSON
    version = data.get("version", "0.0.1").split(".")

    # Increment the version based on the bump type (major, minor, or patch)
    if bump_type == "major":
        version[0] = str(int(version[0]) + 1)
        version[1] = "0"
        version[2] = "0"
    elif bump_type == "minor":
        version[1] = str(int(version[1]) + 1)
        version[2] = "0"
    elif bump_type == "patch":
        version[2] = str(int(version[2]) + 1)
    else:
        raise ValueError("Bump type must be 'major', 'minor', or 'patch'.")

    # Update the version in the JSON
    data["version"] = ".".join(version)

    # Save the updated JSON to the file
    with open(json_file, 'w') as f:
        json.dump(data, f, indent=2)


def calculate_sha256(file_path):
    sha256_hash = hashlib.sha256()
    with open(file_path, "rb") as file:
        for chunk in iter(lambda: file.read(4096), b""):
            sha256_hash.update(chunk)
    return sha256_hash.hexdigest()


def sign_firmware(version_value, sha256_hex, key_path):
    message = f"{OTA_SIGNATURE_DOMAIN}:{version_value}:{sha256_hex}".encode()
    result = subprocess.run(["openssl", "dgst", "-sha256", "-sign", key_path],
                            input=message, capture_output=True, check=True)
    return base64.b64encode(result.stdout).decode("ascii")


def post_build_create_ota_json(version_value, key_path):

    firmware_path = f"../xtouch-bin/ota/xtouch.{version_value}.bin"
    md5, size = calculate_md5_and_size(firmware_path)
    sha256_hex = calculate_sha256(firmware_path)
    manifest = {
        "version": version_value,
        "url": f"https://xperiments.in/xtouch-bin/ota/xtouch.{version_value}.bin",
        "md5": md5,
        "sha256": sha256_hex,
        "sig": sign_firmware(version_value, sha256_hex, key_path),
    }

    manifest_serialized = json.dumps(manifest, indent=2)

    with open("../xtouch-bin/ota/ota.json", "w") as ota_file:
        ota_file.write(manifest_serialized)
    with open("../xtouch-bin/fw/firmware.json", "w") as firmware_manifest_file:
        firmware_manifest_file.write(manifest_serialized)


def post_build_manifest(version_value):

    webusb_manifest_fw_path = f"xtouch.web.{version_value}.bin"

    # Create a new JSON object with the updated version and path values
    webusb_manifest = {
        "name": "xtouch",
        "version": version_value,
        "builds": [
            {
                "chipFamily": "ESP32",
                "parts": [{"path": webusb_manifest_fw_path, "offset": 0}]
            }
        ]
    }

    # Serialize the webusb_manifest as a JSON string
    webusb_manifest_serialized = json.dumps(webusb_manifest, indent=2)

    # If you want to save it to a file, you can do:
    with open("../xtouch-bin/webusb/webusb.manifest.json", "w") as webusb_manifest_file:
        webusb_manifest_file.write(webusb_manifest_serialized)


def post_build_copy_ota_fw(version):
    ota_bin_source = ".pio/build/esp32dev/firmware.bin"
    ota_bin_target = f"../xtouch-bin/ota/xtouch.{version}.bin"
    subprocess.run(['cp', ota_bin_source, ota_bin_target])
    fw_bin_source = ".pio/build/esp32dev/firmware.bin"
    fw_bin_target = f"../xtouch-bin/fw/firmware.bin"
    subprocess.run(['cp', fw_bin_source, fw_bin_target])

def post_build_merge_bin(version):

    web_usb_fw = f"../../../../xtouch-bin/webusb/xtouch.web.{version}.bin"
    esptool_cmd = [
        'esptool.py',
        '--chip', 'ESP32',
        'merge_bin',
        '-o', web_usb_fw,
        '--flash_mode', 'dio',
        '--flash_size', '4MB',
        '0x1000', 'bootloader.bin',
        '0x8000', 'partitions.bin',
        '0x10000', 'firmware.bin'
    ]

    subprocess.run(esptool_cmd, cwd="./.pio/build/esp32dev")


def post_build_action(source, target, env):
    key_path = os.environ.get(OTA_SIGNING_KEY_ENV)
    if not key_path:
        print(f"XTOUCH POSTBUILD: {OTA_SIGNING_KEY_ENV} not set, skipping release publishing")
        return

    with open("version.json", "r") as version_file:
        version_data = json.load(version_file)
        version_value = version_data.get("version", "UNKNOWN")

    delete_bin_files("../xtouch-bin/ota")
    delete_bin_files("../xtouch-bin/webusb")
    post_build_manifest(version_value)
    post_build_copy_ota_fw(version_value)
    post_build_create_ota_json(version_value, key_path)
    post_build_merge_bin(version_value)

    post_build_increment_semver("version.json", bump_type="patch")
    print(f"XTOUCH POSTBUILD")


env.AddPostAction("buildprog", post_build_action)
