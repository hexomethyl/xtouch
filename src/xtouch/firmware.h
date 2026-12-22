#ifndef _XLCD_FIRMWARE
#define _XLCD_FIRMWARE

#include <Arduino.h>
#include <Update.h>
#include <SD.h>
#include <stdio.h>
#include "ota-verify.h"
#include "ota-key.h"
// #include <semver.h>

struct SemVer
{
    int major;
    int minor;
    int patch;
};

bool parseSemVer(const char *version, SemVer &semver)
{
    if (version == nullptr)
        return false;
    int parsed = sscanf(version, "%d.%d.%d", &semver.major, &semver.minor, &semver.patch);
    return parsed == 3;
}

int compareSemVer(const SemVer &v1, const SemVer &v2)
{
    if (v1.major != v2.major)
    {
        return v1.major - v2.major;
    }
    if (v1.minor != v2.minor)
    {
        return v1.minor - v2.minor;
    }
    if (v1.patch != v2.patch)
    {
        return v1.patch - v2.patch;
    }
    return 0; // Both versions are equal
}

bool isSemVerGreaterThan(const SemVer &v1, const SemVer &v2)
{
    return compareSemVer(v1, v2) > 0;
}

bool isSemVerLessThan(const SemVer &v1, const SemVer &v2)
{
    return compareSemVer(v1, v2) < 0;
}

bool isSemVerEqualTo(const SemVer &v1, const SemVer &v2)
{
    return compareSemVer(v1, v2) == 0;
}

#define XTOUCH_FIRMWARE_DOWNLOAD_RETRIES 5
byte xtouch_firmware_updateDownloadRetries = 0;

bool xtouch_firmware_semverNeedsUpdate(const char *compare)
{
    SemVer version1, version2;

    if (parseSemVer(XTOUCH_FIRMWARE_VERSION, version1) && parseSemVer(compare, version2))
    {
        if (isSemVerGreaterThan(version2, version1))
        {
            return true;
        }
        return false;
    }

    return false;
}

void xtouch_firmware_onProgress(size_t currSize, size_t totalSize)
{
    int16_t progress = (currSize * 100) / totalSize;
    lv_label_set_text_fmt(introScreenCaption, LV_SYMBOL_CHARGE " Updating %d%%", progress);
    lv_timer_handler();
    lv_task_handler();
}

bool xtouch_firmware_verifyManifest(JsonDocument &manifest)
{
    return xtouch_ota_verifySignature(xtouch_ota_public_key, manifest["version"].as<const char *>(), manifest["sha256"].as<const char *>(), manifest["sig"].as<const char *>());
}

void xtouch_firmware_rejectUpdate(const char *caption)
{
    lv_label_set_text(introScreenCaption, caption);
    lv_timer_handler();
    lv_task_handler();
    delay(3000);
    xtouch_filesystem_deleteFile(SD, xtouch_paths_firmware_ota_json);
    xtouch_filesystem_deleteFile(SD, xtouch_paths_firmware_manual_json);
    xtouch_filesystem_deleteFile(SD, xtouch_paths_firmware_ota_fw);
    ESP.restart();
}

void xtouch_firmware_checkOnlineFirmwareUpdate(void)
{
    if (!xTouchConfig.xTouchOTAEnabled)
    {
        return;
    }

    lv_label_set_text(introScreenCaption, LV_SYMBOL_CHARGE " Checking for OTA Update");
    lv_timer_handler();
    lv_task_handler();

    bool hasOTAConfigFile = downloadFileToSDCard(xtouch_paths_firmware_ota_file, xtouch_paths_firmware_ota_json);

    if (hasOTAConfigFile)
    {

        DynamicJsonDocument doc = xtouch_filesystem_readJson(SD, xtouch_paths_firmware_ota_json);
        if (xtouch_firmware_semverNeedsUpdate(doc["version"].as<const char *>()))
        {
            if (!xtouch_firmware_verifyManifest(doc))
            {
                lv_label_set_text(introScreenCaption, LV_SYMBOL_WARNING " Invalid update signature");
                lv_timer_handler();
                lv_task_handler();
                delay(3000);
                xtouch_filesystem_deleteFile(SD, xtouch_paths_firmware_ota_json);
                return;
            }

            lv_label_set_text_fmt(introScreenCaption, LV_SYMBOL_CHARGE " Downloading Update %d%%", 0);
            lv_timer_handler();
            lv_task_handler();

            bool xtouch_firmware_hasFirmwareUpdate = downloadFileToSDCard(
                doc["url"].as<const char *>(),
                xtouch_paths_firmware_ota_fw,
                [](int progress)
                {
                    lv_label_set_text_fmt(introScreenCaption, LV_SYMBOL_CHARGE " Downloading Update %d%%", progress);
                    lv_timer_handler();
                    lv_task_handler();
                },
                [](int state)
                {
                    switch (state)
                    {
                    case -1:
                        lv_label_set_text(introScreenCaption, LV_SYMBOL_CHARGE " Verifying Update");
                        break;
                    case 0:
                        lv_label_set_text(introScreenCaption, LV_SYMBOL_CHARGE " Invalid Update Hash");
                        break;
                    case 1:
                        lv_label_set_text(introScreenCaption, LV_SYMBOL_CHARGE " Update Verified");
                        break;
                    }
                    lv_timer_handler();
                    lv_task_handler();
                },
                doc["sha256"].as<const char *>());

            if (xtouch_firmware_hasFirmwareUpdate)
            {
                lv_label_set_text(introScreenCaption, LV_SYMBOL_OK " Update downloaded");
                lv_timer_handler();
                lv_task_handler();
                delay(3000);
                ESP.restart();
            }
            else
            {
                lv_label_set_text_fmt(introScreenCaption, LV_SYMBOL_WARNING " Failed to download update. Retry (%d/%d)", xtouch_firmware_updateDownloadRetries + 1, XTOUCH_FIRMWARE_DOWNLOAD_RETRIES);
                lv_timer_handler();
                lv_task_handler();
                delay(32);
                lv_timer_handler();
                lv_task_handler();
                delay(3000);
                xtouch_firmware_updateDownloadRetries++;
                if (xtouch_firmware_updateDownloadRetries == XTOUCH_FIRMWARE_DOWNLOAD_RETRIES)
                {
                    // we are unable to download correctly the file
                    // disable OTA to be able to boot
                    xTouchConfig.xTouchOTAEnabled = false;
                    xtouch_settings_save();
                    xtouch_filesystem_deleteFile(SD, xtouch_paths_firmware_ota_fw);
                    xtouch_filesystem_deleteFile(SD, xtouch_paths_firmware_ota_json);
                    ESP.restart();
                }
                else
                {
                    xtouch_firmware_checkOnlineFirmwareUpdate();
                }
            }
        }
        else
        {
            xtouch_filesystem_deleteFile(SD, xtouch_paths_firmware_ota_json);
        }
    }
    else
    {
        lv_label_set_text(introScreenCaption, LV_SYMBOL_WARNING " Failed to download update");
        lv_timer_handler();
        lv_task_handler();
        delay(3000);
    }
}

void xtouch_firmware_checkFirmwareUpdate(void)
{
    if (!xtouch_filesystem_exist(SD, xtouch_paths_firmware_ota_fw))
    {
        return;
    }

    const char *manifestPath = xtouch_filesystem_exist(SD, xtouch_paths_firmware_ota_json) ? xtouch_paths_firmware_ota_json : xtouch_paths_firmware_manual_json;
    if (!xtouch_filesystem_exist(SD, manifestPath))
    {
        xtouch_firmware_rejectUpdate(LV_SYMBOL_WARNING " Missing firmware.json");
        return;
    }

    DynamicJsonDocument manifest = xtouch_filesystem_readJson(SD, manifestPath);
    if (!xtouch_firmware_verifyManifest(manifest))
    {
        xtouch_firmware_rejectUpdate(LV_SYMBOL_WARNING " Invalid update signature");
        return;
    }

    File firmware = xtouch_filesystem_open(SD, xtouch_paths_firmware_ota_fw);
    Update.onProgress(xtouch_firmware_onProgress);
    bool updateSucceeded = false;
    if (Update.begin(firmware.size(), U_FLASH))
    {
        bool writeOk = false;
        bool hashOk = false;
        XTouchSha256 hash;
        if (xtouch_sha256_begin(&hash))
        {
            writeOk = true;
            uint8_t buf[1024];
            size_t n;
            while ((n = firmware.read(buf, sizeof(buf))) > 0)
            {
                xtouch_sha256_update(&hash, buf, n);
                if (Update.write(buf, n) != n)
                {
                    writeOk = false;
                    break;
                }
            }
            char hex[65];
            const char *expectedSha256 = manifest["sha256"].as<const char *>();
            hashOk = xtouch_sha256_finishHex(&hash, hex) && expectedSha256 != nullptr && strcmp(hex, expectedSha256) == 0;
        }
        updateSucceeded = writeOk && hashOk ? Update.end() : (Update.abort(), false);
    }
    firmware.close();

    if (updateSucceeded)
    {
        lv_label_set_text(introScreenCaption, LV_SYMBOL_OK " Update finished");
        lv_timer_handler();
        lv_task_handler();
    }
    else
    {
        lv_label_set_text(introScreenCaption, LV_SYMBOL_WARNING " Update error");
        lv_timer_handler();
        lv_task_handler();
        delay(3000);
        lv_label_set_text(introScreenCaption, LV_SYMBOL_TRASH " Deleting firmware file");
        lv_timer_handler();
        lv_task_handler();
    }

    xtouch_filesystem_deleteFile(SD, xtouch_paths_firmware_ota_json);
    xtouch_filesystem_deleteFile(SD, xtouch_paths_firmware_manual_json);
    xtouch_filesystem_deleteFile(SD, xtouch_paths_firmware_ota_fw);

    delay(2000);
    ESP.restart();
}
#endif