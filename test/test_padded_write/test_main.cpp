#include <unity.h>
#include <stdint.h>
#include <string>
#include "xtouch/padded-write.h"

// In-memory stand-in for an SD card file.
struct FakeFile
{
    std::string data;
    size_t position = 0;
    size_t capacity = SIZE_MAX; // bytes the card accepts before writes come back short

    size_t write(const uint8_t *buffer, size_t size)
    {
        size_t accepted = 0;
        while (accepted < size && position < capacity)
        {
            if (position < data.size())
                data[position] = (char)buffer[accepted];
            else
                data.push_back((char)buffer[accepted]);
            position++;
            accepted++;
        }
        return accepted;
    }

    size_t write(uint8_t byte) { return write(&byte, 1); }

    int read() { return position < data.size() ? (unsigned char)data[position++] : -1; }

    void rewind() { position = 0; }
};

static const std::string original = "{\"ssid\":\"home\",\"pwd\":\"hunter22\",\"mqtt\":{\"host\":\"192.168.1.2\"}}";
static const std::string scrubbed = "{\"ssid\":\"home\",\"mqtt\":{\"host\":\"192.168.1.2\"}}";

void setUp() {}

void tearDown() {}

static bool holds(FakeFile &file, const std::string &content, size_t paddedSize)
{
    file.rewind();
    return xtouch_file_holdsPadded(file, content.c_str(), content.size(), paddedSize);
}

void test_in_place_overwrite_pads_and_verifies()
{
    FakeFile file;
    file.data = original;
    TEST_ASSERT_TRUE(xtouch_file_writePadded(file, scrubbed.c_str(), scrubbed.size(), original.size()));
    TEST_ASSERT_EQUAL_STRING((scrubbed + std::string(original.size() - scrubbed.size(), ' ')).c_str(), file.data.c_str());
    TEST_ASSERT_TRUE(file.data.find("hunter22") == std::string::npos);
    TEST_ASSERT_TRUE(holds(file, scrubbed, original.size()));
}

void test_short_content_write_fails()
{
    FakeFile file;
    file.data = original;
    file.capacity = scrubbed.size() - 1;
    TEST_ASSERT_FALSE(xtouch_file_writePadded(file, scrubbed.c_str(), scrubbed.size(), original.size()));
}

void test_short_padding_write_fails_and_leaves_old_tail()
{
    FakeFile file;
    file.data = original;
    file.capacity = scrubbed.size() + 3;
    TEST_ASSERT_FALSE(xtouch_file_writePadded(file, scrubbed.c_str(), scrubbed.size(), original.size()));
    TEST_ASSERT_EQUAL(original.size(), file.data.size());
    TEST_ASSERT_FALSE(holds(file, scrubbed, original.size()));
}

void test_stale_card_fails_read_back()
{
    FakeFile file;
    file.data = original; // writes were acknowledged but never reached the card
    TEST_ASSERT_FALSE(holds(file, scrubbed, original.size()));
}

void test_read_back_rejects_extra_trailing_byte()
{
    FakeFile file;
    file.data = scrubbed + std::string(original.size() - scrubbed.size(), ' ') + " ";
    TEST_ASSERT_FALSE(holds(file, scrubbed, original.size()));
}

void test_read_back_rejects_file_one_byte_short()
{
    FakeFile file;
    file.data = scrubbed + std::string(original.size() - scrubbed.size() - 1, ' ');
    TEST_ASSERT_FALSE(holds(file, scrubbed, original.size()));
}

void test_full_rewrite_is_exact()
{
    FakeFile file;
    TEST_ASSERT_TRUE(xtouch_file_writePadded(file, scrubbed.c_str(), scrubbed.size(), scrubbed.size()));
    TEST_ASSERT_EQUAL_STRING(scrubbed.c_str(), file.data.c_str());
    TEST_ASSERT_TRUE(holds(file, scrubbed, scrubbed.size()));
}

int main(int argc, char **argv)
{
    UNITY_BEGIN();
    RUN_TEST(test_in_place_overwrite_pads_and_verifies);
    RUN_TEST(test_short_content_write_fails);
    RUN_TEST(test_short_padding_write_fails_and_leaves_old_tail);
    RUN_TEST(test_stale_card_fails_read_back);
    RUN_TEST(test_read_back_rejects_extra_trailing_byte);
    RUN_TEST(test_read_back_rejects_file_one_byte_short);
    RUN_TEST(test_full_rewrite_is_exact);
    return UNITY_END();
}
