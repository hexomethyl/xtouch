#ifndef _XLCD_OTA_KEY
#define _XLCD_OTA_KEY

// ECDSA P-256 key that signs firmware manifests (scripts/post-build.py, XTOUCH_OTA_SIGNING_KEY)
const char *xtouch_ota_public_key =
    "-----BEGIN PUBLIC KEY-----\n"
    "MFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAEdjCnZdzXd223N3utfZGmKXjBLKL1\n"
    "ViTKM01+JmV5skiljxTJ9+A3rZQVMtTSeIRGB/c0fpKAsbVCRLNiRfR1eg==\n"
    "-----END PUBLIC KEY-----\n";

#endif
