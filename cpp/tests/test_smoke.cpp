#include <catch2/catch_test_macros.hpp>

#include <rapidfuzz/fuzz.hpp>
#include <toml++/toml.hpp>

#include <string>

TEST_CASE("toolchain smoke: rapidfuzz scores raw strings", "[smoke]") {
    // Python rapidfuzz 3.14.6 defaults to processor=None; the C++ port must
    // reproduce raw-string scores exactly.
    CHECK(rapidfuzz::fuzz::ratio(std::string("Hello"), std::string("hello")) == 80.0);
    CHECK(rapidfuzz::fuzz::WRatio(std::string("Hello"), std::string("hello")) == 80.0);
    CHECK(rapidfuzz::fuzz::partial_ratio(std::string("BROWN"), std::string("the brown fox")) == 0.0);
    CHECK(rapidfuzz::fuzz::ratio(std::string(""), std::string("")) == 100.0);
    CHECK(rapidfuzz::fuzz::WRatio(std::string(""), std::string("")) == 0.0);

    auto alignment = rapidfuzz::fuzz::partial_ratio_alignment(
        std::string("the quick brown fox"), std::string("brown"));
    CHECK(alignment.score == 100.0);
    CHECK(alignment.src_start == 10);
    CHECK(alignment.src_end == 15);
    CHECK(alignment.dest_start == 0);
    CHECK(alignment.dest_end == 5);
}

TEST_CASE("toolchain smoke: u32string scoring", "[smoke]") {
    std::u32string a = U"中文参考文本";
    std::u32string b = U"参考";
    CHECK(rapidfuzz::fuzz::partial_ratio(a, b) == 100.0);
}

TEST_CASE("toolchain smoke: toml++ reads the baseline config", "[smoke]") {
    auto table = toml::parse_file(COTCHER_ASSET_DIR "/config/defaults.toml");
    REQUIRE(table["window"]["base_min_ratio"].value<double>() == 0.9);
    REQUIRE(table["window"]["base_max_ratio"].value<double>() == 1.35);
}