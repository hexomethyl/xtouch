#ifndef _XLCD_NET
#define _XLCD_NET

#include <WiFi.h>
#include <WiFiClient.h>
#include <HTTPClient.h>
#include "ota-verify.h"
#include "ota-certs.h"

bool downloadFileToSDCard(const char *url, const char *fileName, void (*onProgress)(int) = NULL, void (*onHashCheck)(int) = NULL, const char *expectedSha256 = NULL)
{
    if (url == NULL)
    {
        return false;
    }

    WiFiClientSecure wifiClient;
    wifiClient.setCACert(xtouch_ota_ca_certs);

    HTTPClient http;

    String forceHttpsUrl = url;
    forceHttpsUrl.replace("http://", "https://");

    // Begin the HTTP request
    http.begin(wifiClient, forceHttpsUrl);
    http.setFollowRedirects(HTTPC_STRICT_FOLLOW_REDIRECTS); // release downloads redirect via github.com to release-assets.githubusercontent.com

    int httpCode = http.GET();

    bool success = false;

    if (httpCode == HTTP_CODE_OK)
    {
        File file = SD.open(fileName, FILE_WRITE);
        if (file)
        {
            Stream *response = &http.getStream();
            int totalSize = http.getSize();
            int received = 0;
            int lastProgress = -1;
            bool writeOk = true;

            XTouchSha256 hash;
            bool hashing = false;
            if (expectedSha256 != NULL)
            {
                hashing = xtouch_sha256_begin(&hash);
            }

            const int bufferSize = 512;
            uint8_t buffer[bufferSize];
            int bytesRead;

            while ((bytesRead = response->readBytes(buffer, bufferSize)) > 0)
            {
                if (file.write(buffer, bytesRead) != (size_t)bytesRead)
                {
                    writeOk = false;
                    break;
                }
                if (hashing)
                {
                    xtouch_sha256_update(&hash, buffer, bytesRead);
                }
                received += bytesRead;

                if (totalSize > 0)
                {
                    int progress = (int)(((int64_t)received * 100) / totalSize);
                    if (onProgress && progress != lastProgress)
                    {
                        onProgress(progress);
                    }
                    lastProgress = progress;
                }
            }

            file.close();
            success = writeOk && (totalSize <= 0 || received == totalSize);

            if (expectedSha256 != NULL)
            {
                if (onHashCheck)
                {
                    onHashCheck(-1);
                }
                char hex[65];
                bool hashOk = hashing && xtouch_sha256_finishHex(&hash, hex) && strcmp(hex, expectedSha256) == 0;
                success = success && hashOk;
                if (onHashCheck)
                {
                    onHashCheck(success ? 1 : 0);
                }
            }
        }
        else
        {
            Serial.println("Failed to open file for writing");
        }
    }

    // End the HTTP request
    http.end();

    if (!success)
    {
        SD.remove(fileName);
    }

    return success;
}

#endif
