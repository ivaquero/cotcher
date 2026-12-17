#include <catch2/catch_test_macros.hpp>

#include <string>
#include <vector>

#include "controller.hpp"
#include "matcher.hpp"
#include "text.hpp"

namespace {

const std::u32string MATCH =
    U"The reference document holds every passage the user has collected.";
constexpr double TIME = 0.5;
const std::string SUFFIX = ", Time: 0.500s";

struct Recorder {
    std::vector<std::u32string> copied;
    int pastes = 0;
    bool paste_result = true;

    Recorder() = default;
    explicit Recorder(bool result) : paste_result(result) {}

    void copy(const std::u32string& text) { copied.push_back(text); }
    bool paste() {
        ++pastes;
        return paste_result;
    }
};

matcher::MatchOutcome make_outcome(std::u32string match = MATCH, double similarity = 1.0,
                                   std::string window_report = "", bool found = true) {
    return matcher::MatchOutcome{U"text b", std::move(match), similarity, TIME,
                                 std::move(window_report), found};
}

controller::MatchPresentation present(const matcher::MatchOutcome& outcome, Recorder& recorder,
                                      double threshold = 0.8, bool auto_paste = false) {
    return controller::present(
        outcome, threshold, auto_paste,
        [&](const std::u32string& text) { recorder.copy(text); },
        [&]() { return recorder.paste(); });
}

}  // namespace

TEST_CASE("a result with auto-paste off is copied and says so", "[controller]") {
    Recorder recorder;
    const auto presentation = present(make_outcome(), recorder);

    REQUIRE(presentation.matched);
    REQUIRE(presentation.result_text == MATCH);
    REQUIRE(recorder.copied == std::vector<std::u32string>{MATCH});
    REQUIRE(recorder.pastes == 0);
    REQUIRE(presentation.status_text ==
            "Status: Match successful! Auto-copied to clipboard. Similarity: 1.000" + SUFFIX);
}

TEST_CASE("a successful auto-paste is named in the status", "[controller]") {
    Recorder recorder(true);
    const auto presentation = present(make_outcome(), recorder, 0.8, true);

    REQUIRE(recorder.pastes == 1);
    REQUIRE(presentation.status_text ==
            "Status: Match successful! Auto-copied and auto-pasted. Similarity: 1.000" + SUFFIX);
}

TEST_CASE("a failed auto-paste is named in the status", "[controller]") {
    Recorder recorder(false);
    const auto presentation = present(make_outcome(), recorder, 0.8, true);

    REQUIRE(recorder.pastes == 1);
    REQUIRE(presentation.status_text ==
            "Status: Match successful! Auto-copied; auto-paste failed/unsupported. "
            "Similarity: 1.000" + SUFFIX);
}

TEST_CASE("an empty match is neither copied nor pasted", "[controller]") {
    Recorder recorder;
    const auto presentation = present(make_outcome(U""), recorder, 0.8, true);

    REQUIRE(presentation.matched);
    REQUIRE(presentation.result_text.empty());
    REQUIRE(recorder.copied.empty());
    REQUIRE(recorder.pastes == 0);
    REQUIRE(presentation.status_text == "Status: Match successful! Similarity: 1.000" + SUFFIX);
}

TEST_CASE("the window report is appended to the status", "[controller]") {
    Recorder recorder;
    const std::string report = "Window length before expansion: 27~216, chunks: 2";
    const auto presentation = present(make_outcome(MATCH, 1.0, report), recorder);

    const std::string tail = " | " + report;
    REQUIRE(presentation.status_text.size() >= tail.size());
    REQUIRE(presentation.status_text.compare(presentation.status_text.size() - tail.size(),
                                             tail.size(), tail) == 0);
}

TEST_CASE("the threshold is inclusive", "[controller]") {
    Recorder recorder;
    REQUIRE(present(make_outcome(MATCH, 0.8), recorder, 0.8).matched);
}

TEST_CASE("a result below the threshold is not shared", "[controller]") {
    Recorder recorder;
    const auto presentation = present(make_outcome(MATCH, 0.4), recorder, 0.8, true);

    REQUIRE_FALSE(presentation.matched);
    REQUIRE(presentation.result_text == text::utf8_decode_lossy(controller::NO_MATCH_RESULT_TEXT));
    REQUIRE(recorder.copied.empty());
    REQUIRE(recorder.pastes == 0);
    REQUIRE(presentation.status_text == "Status: No match found. Best similarity: 0.400" + SUFFIX);
}

TEST_CASE("a miss is not a match even at a perfect similarity", "[controller]") {
    Recorder recorder;
    const auto presentation = present(make_outcome(MATCH, 1.0, "", false), recorder, 0.8, true);

    REQUIRE_FALSE(presentation.matched);
    REQUIRE(presentation.result_text == text::utf8_decode_lossy(controller::NO_MATCH_RESULT_TEXT));
    REQUIRE(recorder.copied.empty());
    REQUIRE(recorder.pastes == 0);
}