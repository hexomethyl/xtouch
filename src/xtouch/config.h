#ifndef _XLCD_JSONCONFIG
#define _XLCD_JSONCONFIG

#include <ArduinoJson.h>
#include <Preferences.h>
#include "filesystem.h"
#include "paths.h"
#include "safecopy.h"
#include "padded-write.h"

/*
/xtouch.json (root of the SD card):
{
  "ssid": "<wifi ssid>", "pwd": "<wifi password>", "timeout": 3000, "coldboot": 5000,
  "mqtt": { "host": "<printer ip>", "accessCode": "<printer access code>", "serialNumber": "<printer serial>",
            "printerModel": "<model code, e.g. C11>", "insecureTls": false }
}
"pwd" and "mqtt.accessCode" move to NVS (namespace "xtouch") and are removed from the file once a WiFi / printer
connection using them succeeds. "mqtt.insecureTls": true (JSON boolean) skips printer certificate verification.
*/

#define XTOUCH_CONFIG_NVS_NAMESPACE "xtouch"
#define XTOUCH_CONFIG_NVS_WIFI_PASSWORD "wifiPwd"
#define XTOUCH_CONFIG_NVS_ACCESS_CODE "accessCode"

enum XTouchConfigStatus
{
    XTOUCH_CONFIG_OK,
    XTOUCH_CONFIG_MISSING_FILE,
    XTOUCH_CONFIG_INVALID,
    XTOUCH_CONFIG_MISSING_SECRETS
};

enum XTouchSecret
{
    XTOUCH_SECRET_WIFI_PASSWORD,
    XTOUCH_SECRET_ACCESS_CODE
};

bool xtouch_config_pendingWifiPassword = false; // value came from the file and is not yet in NVS
bool xtouch_config_pendingAccessCode = false;

// Fills xTouchConfig from /xtouch.json, taking pwd / accessCode from NVS when the file no longer holds them.
XTouchConfigStatus xtouch_load_config()
{
    xTouchConfig.xTouchWifiTimeout = 3000;
    xTouchConfig.xTouchColdbootTimeout = 5000;
    xTouchConfig.xTouchInsecureTls = false;
    xtouch_config_pendingWifiPassword = false;
    xtouch_config_pendingAccessCode = false;

    if (!xtouch_filesystem_exist(SD, xtouch_paths_config))
        return XTOUCH_CONFIG_MISSING_FILE;

    DynamicJsonDocument config = xtouch_filesystem_readJson(SD, xtouch_paths_config);
    JsonObjectConst mqtt = config["mqtt"].as<JsonObjectConst>();

    int wifiTimeout = config["timeout"].as<int>();
    if (wifiTimeout > 0)
        xTouchConfig.xTouchWifiTimeout = wifiTimeout;
    int coldbootTimeout = config["coldboot"].as<int>();
    if (coldbootTimeout > 0)
        xTouchConfig.xTouchColdbootTimeout = coldbootTimeout;

    if (!xtouch_copyStringChecked(xTouchConfig.xTouchSSID, config["ssid"].as<const char *>(), 1) ||
        !xtouch_copyStringChecked(xTouchConfig.xTouchHost, mqtt["host"].as<const char *>(), 1) ||
        !xtouch_copyStringChecked(xTouchConfig.xTouchSerialNumber, mqtt["serialNumber"].as<const char *>(), 1) ||
        !xtouch_copyStringChecked(xTouchConfig.xTouchPrinterModel, mqtt["printerModel"].as<const char *>(), 1))
        return XTOUCH_CONFIG_INVALID;

    xTouchConfig.xTouchInsecureTls = mqtt["insecureTls"].is<bool>() && mqtt["insecureTls"].as<bool>();

    bool fromFilePwd = !config["pwd"].isNull();
    bool fromFileCode = !mqtt["accessCode"].isNull();
    if (fromFilePwd && !xtouch_copyStringChecked(xTouchConfig.xTouchWifiPassword, config["pwd"].as<const char *>(), 0))
        return XTOUCH_CONFIG_INVALID; // 0..64 bytes: open network .. 64-hex PSK
    if (fromFileCode && !xtouch_copyStringChecked(xTouchConfig.xTouchAccessCode, mqtt["accessCode"].as<const char *>(), 1))
        return XTOUCH_CONFIG_INVALID;
    bool hasPwd = fromFilePwd, hasCode = fromFileCode;
    if (!hasPwd || !hasCode)
    {
        Preferences prefs;
        if (prefs.begin(XTOUCH_CONFIG_NVS_NAMESPACE, true)) // false when the namespace does not exist yet
        {
            if (!hasPwd)
                hasPwd = prefs.getString(XTOUCH_CONFIG_NVS_WIFI_PASSWORD, xTouchConfig.xTouchWifiPassword, sizeof(xTouchConfig.xTouchWifiPassword)) > 0;
            if (!hasCode)
                hasCode = prefs.getString(XTOUCH_CONFIG_NVS_ACCESS_CODE, xTouchConfig.xTouchAccessCode, sizeof(xTouchConfig.xTouchAccessCode)) > 0;
            prefs.end();
        }
    }
    if (!hasPwd || !hasCode)
        return XTOUCH_CONFIG_MISSING_SECRETS;
    xtouch_config_pendingWifiPassword = fromFilePwd;
    xtouch_config_pendingAccessCode = fromFileCode;
    return XTOUCH_CONFIG_OK;
}

// Rewrites /xtouch.json without the secret, overwriting the old bytes in place so they do not survive in freed FAT clusters.
bool xtouch_config_scrubSecret(XTouchSecret secret)
{
    File source = SD.open(xtouch_paths_config, FILE_READ);
    if (!source)
        return false;
    size_t originalSize = source.size();
    DynamicJsonDocument config(1024);
    DeserializationError error = deserializeJson(config, source);
    source.close();
    if (error)
        return false;
    if (secret == XTOUCH_SECRET_WIFI_PASSWORD)
        config.remove("pwd");
    else
        config["mqtt"].remove("accessCode");
    String scrubbed;
    serializeJsonPretty(config, scrubbed);
    if (scrubbed.length() > originalSize)
    {
        scrubbed = "";
        serializeJson(config, scrubbed);
    }
    File target = scrubbed.length() <= originalSize ? SD.open(xtouch_paths_config, "r+") : File();
    bool inPlace = (bool)target;
    if (!inPlace)
        target = SD.open(xtouch_paths_config, FILE_WRITE);
    if (!target)
        return false;
    size_t expectedSize = inPlace ? originalSize : scrubbed.length(); // in place: pad with spaces, which ArduinoJson ignores
    bool written = xtouch_file_writePadded(target, scrubbed.c_str(), scrubbed.length(), expectedSize);
    target.close();
    if (!written)
        return false;
    // File::close() cannot report a failed flush, so read the file back before reporting success.
    File check = SD.open(xtouch_paths_config, FILE_READ);
    if (!check)
        return false;
    bool verified = xtouch_file_holdsPadded(check, scrubbed.c_str(), scrubbed.length(), expectedSize);
    check.close();
    return verified;
}

// Moves a secret read from /xtouch.json into NVS once a connection has proven it correct, then removes it from the file.
void xtouch_config_commitSecret(XTouchSecret secret)
{
    bool isWifiPassword = secret == XTOUCH_SECRET_WIFI_PASSWORD;
    bool &pending = isWifiPassword ? xtouch_config_pendingWifiPassword : xtouch_config_pendingAccessCode;
    const char *key = isWifiPassword ? XTOUCH_CONFIG_NVS_WIFI_PASSWORD : XTOUCH_CONFIG_NVS_ACCESS_CODE;
    const char *value = isWifiPassword ? xTouchConfig.xTouchWifiPassword : xTouchConfig.xTouchAccessCode;
    if (!pending)
        return;

    Preferences prefs;
    if (!prefs.begin(XTOUCH_CONFIG_NVS_NAMESPACE, false))
    {
        ConsoleError.println(F("[XTouch][CONFIG] NVS open failed, secret kept in xtouch.json"));
        return;
    }
    prefs.putString(key, value);
    bool stored = prefs.isKey(key) && prefs.getString(key) == value;
    prefs.end();
    if (!stored)
    {
        ConsoleError.println(F("[XTouch][CONFIG] NVS write failed, secret kept in xtouch.json"));
        return;
    }

    if (!xtouch_config_scrubSecret(secret))
    {
        ConsoleError.println(F("[XTouch][CONFIG] Could not remove secret from xtouch.json"));
        return;
    }

    pending = false;
    if (isWifiPassword)
    {
        ConsoleInfo.println(F("[XTouch][CONFIG] WiFi password moved to NVS"));
    }
    else
    {
        ConsoleInfo.println(F("[XTouch][CONFIG] Access code moved to NVS"));
    }
}

#endif
