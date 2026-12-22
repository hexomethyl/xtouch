#ifndef _XLCD_JSONCONFIG
#define _XLCD_JSONCONFIG

#include <ArduinoJson.h>
#include "filesystem.h"
#include "paths.h"

/*
{
  "ssid": "<wifi ssid>",
  "pwd": "<wifi password>",
  "timeout": "3000",
  "coldboot": "5000",
  "mqtt": {
    "host": "<printer ip>",
    "accessCode": "<printer access code>",
    "serialNumber": "<printer serial>",
    "printerModel": "<model code, e.g. P1P>"
  }
}
*/
DynamicJsonDocument xtouch_load_config()
{
    DynamicJsonDocument config = xtouch_filesystem_readJson(SD, xtouch_paths_config);

    strcpy(xTouchConfig.xTouchAccessCode, config["mqtt"]["accessCode"].as<const char *>());
    strcpy(xTouchConfig.xTouchSerialNumber, config["mqtt"]["serialNumber"].as<const char *>());
    strcpy(xTouchConfig.xTouchHost, config["mqtt"]["host"].as<const char *>());
    strcpy(xTouchConfig.xTouchPrinterModel, config["mqtt"]["printerModel"].as<const char *>());

    return xtouch_filesystem_readJson(SD, xtouch_paths_config);
}

#endif