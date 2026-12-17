#include <catch2/catch_test_macros.hpp>

#include <filesystem>
#include <string>

#include <toml++/toml.hpp>

#include "matcher.hpp"
#include "text.hpp"

namespace {

std::u32string u32(const toml::node_view<const toml::node>& view) {
    return text::utf8_decode_lossy(*view.value<std::string>());
}

std::u32string build_document(const std::u32string& filler, const std::u32string& target,
                              int percent, int length) {
    const int head_length = length * percent / 100;
    std::u32string head;
    while (static_cast<int>(head.size()) < head_length) {
        head += filler;
    }
    head.resize(head_length);
    std::u32string tail;
    while (static_cast<int>(tail.size()) < length - head_length) {
        tail += filler;
    }
    tail.resize(length - head_length);
    return head + target + tail;
}

}  // namespace

TEST_CASE("the C++ matcher reproduces the Python contract fixtures", "[contract]") {
    const auto path = std::filesystem::path(COTCHER_ASSET_DIR) / "tests" / "fixtures" /
                      "contract.toml";
    REQUIRE(std::filesystem::is_regular_file(path));
    const auto fixture = toml::parse_file(path.string());
    const std::u32string filler = u32(fixture["constants"]["filler"]);
    const std::u32string target = u32(fixture["constants"]["target"]);

    const auto* cases = fixture["case"].as_array();
    REQUIRE(cases != nullptr);
    REQUIRE_FALSE(cases->empty());

    for (const auto& entry : *cases) {
        const auto& case_table = entry.ref<toml::table>();
        const std::string name = *case_table["name"].value<std::string>();
        CAPTURE(name);

        std::u32string text_a;
        if (case_table.contains("doc_percent")) {
            text_a = build_document(filler, target,
                                    static_cast<int>(*case_table["doc_percent"].value<int64_t>()),
                                    static_cast<int>(*case_table["doc_length"].value<int64_t>()));
        } else {
            text_a = u32(case_table["text_a"]);
        }
        const std::u32string text_b = u32(case_table["text_b"]);

        matcher::TextMatcher matcher(text_a, *case_table["similarity_threshold"].value<double>(),
                                     *case_table["time_threshold"].value<double>(),
                                     static_cast<int>(*case_table["chunk_size"].value<int64_t>()),
                                     *case_table["window_width_scale"].value<double>());
        const auto result =
            matcher.find_best_match(text_b, *case_table["start_from_last_pos"].value<bool>());

        REQUIRE(result.found() == *case_table["expected_found"].value<bool>());
        REQUIRE(result.similarity == *case_table["expected_similarity"].value<double>());
        REQUIRE(result.end_index ==
                static_cast<int>(*case_table["expected_end_index"].value<int64_t>()));
        REQUIRE(result.text == u32(case_table["expected_match"]));
        REQUIRE(matcher.get_last_window_report() ==
                *case_table["expected_report"].value<std::string>());
    }
}