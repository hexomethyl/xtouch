#ifndef _XLCD_PADDED_WRITE
#define _XLCD_PADDED_WRITE

#include <stddef.h>
#include <stdint.h>
#include <string.h>

// Writes content, then spaces up to paddedSize; true only when the file accepted every byte.
template <typename FileT>
bool xtouch_file_writePadded(FileT &file, const char *content, size_t length, size_t paddedSize)
{
    if (length > 0 && file.write((const uint8_t *)content, length) != length)
        return false;
    uint8_t spaces[32];
    memset(spaces, ' ', sizeof(spaces));
    for (size_t written = length; written < paddedSize;)
    {
        size_t chunk = paddedSize - written < sizeof(spaces) ? paddedSize - written : sizeof(spaces);
        if (file.write(spaces, chunk) != chunk)
            return false;
        written += chunk;
    }
    return true;
}

// True when the file holds exactly content followed by spaces up to paddedSize and nothing else.
template <typename FileT>
bool xtouch_file_holdsPadded(FileT &file, const char *content, size_t length, size_t paddedSize)
{
    for (size_t i = 0; i < length; i++)
        if (file.read() != (int)(unsigned char)content[i])
            return false;
    for (size_t i = length; i < paddedSize; i++)
        if (file.read() != ' ')
            return false;
    return file.read() == -1;
}

#endif
