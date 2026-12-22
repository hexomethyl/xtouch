#ifndef XtouchAutoGrowBufferStream_h
#define XtouchAutoGrowBufferStream_h

#include <Arduino.h>
#include <Stream.h>

#define XTOUCH_STREAM_MAX_SIZE 32768

// XtouchAutoGrowBufferStream class definition
class XtouchAutoGrowBufferStream : public Stream
{
private:
   // Invariant: when _buffer != NULL, buffer_size >= _len + 1 and _buffer[_len] == '\0'
   size_t _len;          // Current length of data in the buffer
   size_t buffer_size;   // Size of the buffer
   char* _buffer;        // Buffer pointer
   bool _overflowed;     // A byte was dropped because the buffer could not grow

public:
  // Constructor
  XtouchAutoGrowBufferStream();

  // Destructor
  ~XtouchAutoGrowBufferStream() {
    free(this->_buffer); // Free dynamically allocated memory
  }

  // Conversion operators
  operator const uint8_t *() const { return NULL; }
  operator const char *() const { return (const char*)NULL; }

  // Get the current length of data in the buffer
  size_t current_length() const { return _len; }

  // True when the current message did not fit and was truncated
  bool overflowed() const { return _overflowed; }

  // Stream-related methods
  bool listen() { return true; }
  void end() {}
  bool isListening() { return true; }
  int peek();

  // Stream virtual methods
  virtual size_t write(uint8_t byte);
  virtual int read();
  virtual int available();
  virtual void flush();

  // Get the buffer pointer
  const char* get_buffer() const { return _buffer; }
  bool includes(const char* target);

  using Print::write; // Allow write methods from the Print class
};

#endif
