#include "autogrowstream.h"
#include <Arduino.h>

#define BUFFER_INCREMENTS 128

// Constructor for XtouchAutoGrowBufferStream
XtouchAutoGrowBufferStream::XtouchAutoGrowBufferStream()
{
    this->_len = 0;
    this->_overflowed = false;
    this->_buffer = (char*)malloc(BUFFER_INCREMENTS); // Allocate initial buffer
    this->buffer_size = this->_buffer ? BUFFER_INCREMENTS : 0;
    if (this->_buffer)
        this->_buffer[0] = '\0';
}


bool XtouchAutoGrowBufferStream::includes(const char* target) {
  return this->_buffer != NULL && strstr(this->_buffer, target) != nullptr;
}

// Write a byte to the buffer
size_t XtouchAutoGrowBufferStream::write(uint8_t byte) {
    if (this->_len + 1 >= XTOUCH_STREAM_MAX_SIZE)
    {
        this->_overflowed = true;
        return 0;
    }
    if (this->_len + 2 > this->buffer_size) // room for this byte and the trailing NUL
    {
        auto tmp = (char *)realloc(this->_buffer, this->buffer_size + BUFFER_INCREMENTS);
        if (tmp == NULL)
        {
            Serial.println("Failed to grow buffer");
            this->_overflowed = true;
            return 0;
        }
        this->_buffer = tmp;
        this->buffer_size += BUFFER_INCREMENTS;
    }
    this->_buffer[this->_len++] = byte;
    this->_buffer[this->_len] = '\0';
    return 1;
}

// Flush the buffer, resetting its length and potentially shrinking it
void XtouchAutoGrowBufferStream::flush() {
  this->_len = 0;
  this->_overflowed = false;
  // Shrink the buffer
  auto tmp = (char *)realloc(this->_buffer, BUFFER_INCREMENTS);
  if (tmp != NULL)
  {
    this->_buffer = tmp;
    this->buffer_size = BUFFER_INCREMENTS;
  }
  if (this->_buffer != NULL)
    this->_buffer[0] = '\0';
}

// Dummy read method (not implemented)
int XtouchAutoGrowBufferStream::read() {
  return 0;
}

// Dummy peek method (not implemented)
int XtouchAutoGrowBufferStream::peek() {
  return 0;
}

// Dummy available method (always returns 1)
int XtouchAutoGrowBufferStream::available() {
  return 1;
}
