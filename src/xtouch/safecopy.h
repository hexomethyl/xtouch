#ifndef _XLCD_SAFECOPY
#define _XLCD_SAFECOPY

#include <stddef.h>
#include <string.h>

// Copies src into a fixed char array, truncating to fit; a null src yields "".
template <size_t N>
void xtouch_copyString(char (&dst)[N], const char *src)
{
    strlcpy(dst, src != nullptr ? src : "", N);
}

// Copies src only when it is non-null and minLen <= strlen(src) < N; otherwise dst is "" and false is returned.
template <size_t N>
bool xtouch_copyStringChecked(char (&dst)[N], const char *src, size_t minLen)
{
    dst[0] = '\0';
    if (src == nullptr)
        return false;
    size_t length = strlen(src);
    if (length < minLen || length >= N)
        return false;
    memcpy(dst, src, length + 1);
    return true;
}

#endif
