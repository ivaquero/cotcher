#include <catch2/catch_test_macros.hpp>

#include <string>

#include "encoding.hpp"
#include "test_util.hpp"

namespace {

const std::u32string SAMPLE = U"中文参考文本：快速棕色狐狸跳过懒狗。";

const std::string UTF8_BYTES =
    "\xe4\xb8\xad\xe6\x96\x87\xe5\x8f\x82\xe8\x80\x83\xe6\x96\x87\xe6\x9c\xac\xef\xbc\x9a"
    "\xe5\xbf\xab\xe9\x80\x9f\xe6\xa3\x95\xe8\x89\xb2\xe7\x8b\x90\xe7\x8b\xb8\xe8\xb7\xb3"
    "\xe8\xbf\x87\xe6\x87\x92\xe7\x8b\x97\xe3\x80\x82";
const std::string UTF8_BOM_BYTES = "\xef\xbb\xbf" + UTF8_BYTES;
const std::string GB18030_BYTES =
    "\xd6\xd0\xce\xc4\xb2\xce\xbf\xbc\xce\xc4\xb1\xbe\xa3\xba\xbf\xec\xcb\xd9\xd7\xd8\xc9\xab"
    "\xba\xfc\xc0\xea\xcc\xf8\xb9\xfd\xc0\xc1\xb9\xb7\xa1\xa3";
const std::string UTF16_BYTES =
    "\xff\xfe\x2d\x4e\x87\x65\xc2\x53\x03\x80\x87\x65\x2c\x67\x1a\xff\xeb\x5f\x1f\x90\xd5\x68"
    "\x72\x82\xd0\x72\xf8\x72\xf3\x8d\xc7\x8f\xd2\x61\xd7\x72\x02\x30";

}  // namespace

TEST_CASE("plain utf-8 opens", "[encoding]") {
    test_util::TempDir tmp;
    REQUIRE(encoding::read_text_file(tmp.write("utf8.txt", UTF8_BYTES)) == SAMPLE);
}

TEST_CASE("utf-8 bom is stripped", "[encoding]") {
    test_util::TempDir tmp;
    REQUIRE(encoding::read_text_file(tmp.write("bom.txt", UTF8_BOM_BYTES)) == SAMPLE);
}

TEST_CASE("gb18030 is accepted", "[encoding]") {
    test_util::TempDir tmp;
    REQUIRE(encoding::read_text_file(tmp.write("gbk.txt", GB18030_BYTES)) == SAMPLE);
}

TEST_CASE("utf-16 with bom is accepted", "[encoding]") {
    test_util::TempDir tmp;
    REQUIRE(encoding::read_text_file(tmp.write("utf16.txt", UTF16_BYTES)) == SAMPLE);
}

TEST_CASE("undecodable bytes still return text", "[encoding]") {
    test_util::TempDir tmp;
    const auto text = encoding::read_text_file(tmp.write("binary.txt", "ok\x80\xffend"));
    REQUIRE(text.find(U"ok") != std::u32string::npos);
}

TEST_CASE("a file that cannot be opened throws", "[encoding]") {
    test_util::TempDir tmp;
    REQUIRE_THROWS_AS(encoding::read_text_file(tmp.path() / "absent.txt"), std::runtime_error);
}