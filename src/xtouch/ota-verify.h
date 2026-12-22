#ifndef _XLCD_OTA_VERIFY
#define _XLCD_OTA_VERIFY

#include <stddef.h>
#include <stdio.h>
#include <string.h>
#include "mbedtls/base64.h"
#include "mbedtls/md.h"
#include "mbedtls/pk.h"

// Signed message: "xtouch-fw-v1:<version>:<sha256 lowercase hex>"; ECDSA P-256 over SHA-256, DER, base64 in manifest "sig".
#define XTOUCH_OTA_SIGNATURE_DOMAIN "xtouch-fw-v1"

typedef struct { mbedtls_md_context_t ctx; } XTouchSha256;

bool xtouch_sha256_begin(XTouchSha256 *hash)
{
    mbedtls_md_init(&hash->ctx);
    const mbedtls_md_info_t *info = mbedtls_md_info_from_type(MBEDTLS_MD_SHA256);
    if (info == NULL || mbedtls_md_setup(&hash->ctx, info, 0) != 0 || mbedtls_md_starts(&hash->ctx) != 0)
    {
        mbedtls_md_free(&hash->ctx);
        return false;
    }
    return true;
}

void xtouch_sha256_update(XTouchSha256 *hash, const unsigned char *data, size_t length) { mbedtls_md_update(&hash->ctx, data, length); }

// Finishes and frees the context; writes 64 lowercase hex chars + NUL.
bool xtouch_sha256_finishHex(XTouchSha256 *hash, char hexOut[65])
{
    unsigned char digest[32];
    bool ok = mbedtls_md_finish(&hash->ctx, digest) == 0;
    mbedtls_md_free(&hash->ctx);
    hexOut[0] = '\0';
    if (!ok)
        return false;
    for (int i = 0; i < 32; i++)
        snprintf(hexOut + i * 2, 3, "%02x", digest[i]);
    return true;
}

bool xtouch_ota_verifySignature(const char *publicKeyPem, const char *version, const char *sha256Hex, const char *signatureBase64)
{
    if (publicKeyPem == NULL || version == NULL || sha256Hex == NULL || signatureBase64 == NULL || strlen(sha256Hex) != 64)
        return false;
    char message[128];
    int messageLength = snprintf(message, sizeof(message), XTOUCH_OTA_SIGNATURE_DOMAIN ":%s:%s", version, sha256Hex);
    if (messageLength < 0 || (size_t)messageLength >= sizeof(message))
        return false;
    unsigned char digest[32];
    const mbedtls_md_info_t *info = mbedtls_md_info_from_type(MBEDTLS_MD_SHA256);
    if (info == NULL || mbedtls_md(info, (const unsigned char *)message, (size_t)messageLength, digest) != 0)
        return false;
    unsigned char signature[128];
    size_t signatureLength = 0;
    if (mbedtls_base64_decode(signature, sizeof(signature), &signatureLength, (const unsigned char *)signatureBase64, strlen(signatureBase64)) != 0)
        return false;
    mbedtls_pk_context key;
    mbedtls_pk_init(&key);
    int result = mbedtls_pk_parse_public_key(&key, (const unsigned char *)publicKeyPem, strlen(publicKeyPem) + 1);
    if (result == 0 && !mbedtls_pk_can_do(&key, MBEDTLS_PK_ECKEY))
        result = -1;
    if (result == 0)
        result = mbedtls_pk_verify(&key, MBEDTLS_MD_SHA256, digest, sizeof(digest), signature, signatureLength);
    mbedtls_pk_free(&key);
    return result == 0;
}

#endif
