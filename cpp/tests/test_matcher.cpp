#include <catch2/catch_test_macros.hpp>

#include <chrono>
#include <cmath>
#include <string>
#include <vector>

#include "matcher.hpp"
#include "params.hpp"
#include "text.hpp"

namespace {

const std::u32string FILLER =
    U"The quick brown fox jumps over the lazy dog while the afternoon sun drifts "
    U"slowly across the empty courtyard and nobody in the house says a word. ";
const std::u32string TARGET =
    U"Cotcher matches the clipboard text against a reference document and shows "
    U"the most similar passage it can find inside that document, highlighting "
    U"every shared English word in bold red.";
constexpr int DOCUMENT_LENGTH = 120000;
constexpr double THRESHOLD = 0.8;

std::u32string repeat(const std::u32string& unit, int times) {
    std::u32string out;
    out.reserve(unit.size() * times);
    for (int i = 0; i < times; ++i) {
        out += unit;
    }
    return out;
}

std::u32string build_document(int percent) {
    const int head_length = DOCUMENT_LENGTH * percent / 100;
    const std::u32string head =
        repeat(FILLER, head_length / static_cast<int>(FILLER.size()) + 1).substr(0, head_length);
    const std::u32string tail =
        repeat(FILLER, DOCUMENT_LENGTH / static_cast<int>(FILLER.size()) + 2)
            .substr(0, DOCUMENT_LENGTH - head_length);
    return head + TARGET + tail;
}

matcher::TextMatcher make_matcher(const std::u32string& text_a, int chunk_size) {
    return matcher::TextMatcher(text_a, THRESHOLD, 20.0, chunk_size, 1.0);
}

bool contains(const std::u32string& haystack, const std::u32string& needle) {
    return haystack.find(needle) != std::u32string::npos;
}

void require_matches_whole_text(const std::u32string& text_a, const std::u32string& text_b,
                                int chunk_size) {
    auto matcher = make_matcher(text_a, chunk_size);
    const auto result = matcher.find_best_match(text_b);
    REQUIRE(result.found());
    REQUIRE(result.similarity == 1.0);
    REQUIRE(result.text == text_b);
    REQUIRE(result.end_index == static_cast<int>(text_b.size()) - 1);
}

class PretendChineseTokenizer : public text::Tokenizer {
public:
    bool is_word_char(char32_t ch) const override {
        return ch == U'一' || ch == U'二' || ch == U'三';
    }
    bool is_apostrophe(char32_t) const override { return false; }
    bool is_trailing_punctuation(char32_t) const override { return false; }
    bool is_boundary(const std::u32string&, int, int) const override { return true; }
    std::vector<std::u32string> extract_tokens(const std::u32string& text) const override {
        return text.empty() ? std::vector<std::u32string>{}
                            : std::vector<std::u32string>{U"AA", U"BB"};
    }
};

}  // namespace

TEST_CASE("repeated paragraphs match end to end", "[matcher]") {
    const std::u32string sentence = U"The quick brown fox jumps over. ";
    require_matches_whole_text(repeat(sentence, 12), repeat(sentence, 6), 60);
}

TEST_CASE("repeated paragraphs match at many chunk sizes", "[matcher]") {
    const std::u32string sentence = U"The quick brown fox jumps over. ";
    for (int chunk_size : {50, 60, 90, 100, 150}) {
        CAPTURE(chunk_size);
        require_matches_whole_text(repeat(sentence, 12), repeat(sentence, 6), chunk_size);
    }
}

TEST_CASE("uniform repetition under a coarse grid gap resolves to the earliest window",
          "[matcher]") {
    const std::u32string sentence = U"The quick brown fox jumps over. ";
    require_matches_whole_text(repeat(sentence, 12), repeat(sentence, 6), 128);
}

TEST_CASE("target is found at every position and chunk size", "[matcher]") {
    for (int percent : {5, 50, 95}) {
        const std::u32string document = build_document(percent);
        for (int chunk_size : {50, 80, 120, 150}) {
            CAPTURE(percent, chunk_size);
            auto matcher = make_matcher(document, chunk_size);
            const auto result = matcher.find_best_match(TARGET);
            REQUIRE(result.similarity >= THRESHOLD);
            REQUIRE(contains(result.text, TARGET));
            REQUIRE(result.found());
            REQUIRE(matcher.get_last_window_report().find(", chunks:") != std::string::npos);
        }
    }
}

TEST_CASE("chunked and single block agree on the same text", "[matcher]") {
    for (int chunk_size : {200, 300, 500}) {
        CAPTURE(chunk_size);
        auto matcher = make_matcher(build_document(50), chunk_size);
        const auto result = matcher.find_best_match(TARGET);
        REQUIRE(result.similarity >= THRESHOLD);
        REQUIRE(contains(result.text, TARGET));
    }
}

TEST_CASE("first occurrence wins when the tail also has a copy", "[matcher]") {
    const std::u32string notes =
        U"Chapter notes and assorted remarks about the harbour, the tide tables "
        U"and the ferry schedule fill this paragraph with material that repeats "
        U"nowhere at all in the rest of the document. ";
    const std::u32string passage =
        U"The reasoning behind the decision was written down at length: the "
        U"reference document holds every passage the user has collected so far, "
        U"and the clipboard text is compared against all of it to surface the "
        U"closest match. ";
    const std::u32string closing =
        U"After the passage above the document merely trails off with a few "
        U"closing remarks that carry no further information of any kind. ";
    const std::u32string text_a =
        repeat(notes, 20) + passage + repeat(notes, 40) + passage + closing;
    const int first_end =
        static_cast<int>(text_a.find(passage)) + static_cast<int>(passage.size()) - 1;
    for (int chunk_size : {60, 100, 128, 150, 200}) {
        CAPTURE(chunk_size);
        auto matcher = make_matcher(text_a, chunk_size);
        const auto result = matcher.find_best_match(passage);
        REQUIRE(result.similarity >= THRESHOLD);
        REQUIRE(result.text == passage);
        REQUIRE(result.end_index <= first_end);
    }
}

TEST_CASE("advance: recovered end caps the window core end", "[matcher]") {
    auto matcher = make_matcher(repeat(U"x", 500), 200);
    matcher.last_search_end_pos = 0;
    matcher.advance_search_position(10, 50, 30);
    REQUIRE(matcher.last_search_end_pos == 31);
}

TEST_CASE("advance: window core end wins when it is smaller", "[matcher]") {
    auto matcher = make_matcher(repeat(U"x", 500), 200);
    matcher.last_search_end_pos = 0;
    matcher.advance_search_position(10, 20, 30);
    REQUIRE(matcher.last_search_end_pos == 20);
}

TEST_CASE("advance: position never moves backwards", "[matcher]") {
    auto matcher = make_matcher(repeat(U"x", 500), 200);
    matcher.last_search_end_pos = 0;
    matcher.advance_search_position(40, -1, -1);
    REQUIRE(matcher.last_search_end_pos == 40);
}

TEST_CASE("advance: missing window core falls back to the match end", "[matcher]") {
    auto matcher = make_matcher(repeat(U"x", 500), 200);
    matcher.last_search_end_pos = 0;
    matcher.advance_search_position(5, -1, 25);
    REQUIRE(matcher.last_search_end_pos == 26);
}

namespace {

const std::u32string ECHO =
    U"Cotcher matches the clipboard text against a reference document and then "
    U"highlights every shared English word in bold red. ";

void require_no_overshoot(const std::u32string& text_a, const std::u32string& text_b,
                          int chunk_size) {
    const int true_end =
        static_cast<int>(text_a.find(text_b)) + static_cast<int>(text_b.size()) - 1;
    auto matcher = make_matcher(text_a, chunk_size);
    const auto result = matcher.find_best_match(text_b);
    REQUIRE(result.similarity >= THRESHOLD);
    REQUIRE(contains(result.text, text_b));
    REQUIRE(result.end_index <= true_end);
    REQUIRE(matcher.get_last_window_report().find(", chunks:") != std::string::npos);
}

}  // namespace

TEST_CASE("the first occurrence beats an echoing tail", "[matcher]") {
    const std::u32string text_a = repeat(ECHO, 20) + TARGET + repeat(ECHO, 40);
    for (int chunk_size : {60, 100, 120}) {
        CAPTURE(chunk_size);
        require_no_overshoot(text_a, TARGET, chunk_size);
    }
}

TEST_CASE("target near the five percent mark at a hundred char chunk", "[matcher]") {
    require_no_overshoot(build_document(5), TARGET, 100);
}

TEST_CASE("letters digits and underscore are word characters", "[matcher]") {
    for (char32_t ch : {U'a', U'Z', U'7', U'_'}) {
        REQUIRE(text::is_ascii_word_char(ch));
    }
}

TEST_CASE("separators non-ascii and apostrophes are not word characters", "[matcher]") {
    for (char32_t ch : {U' ', U'.', U'-', U'\'', U'é', U'中'}) {
        REQUIRE_FALSE(text::is_ascii_word_char(ch));
    }
}

TEST_CASE("a word glued to an underscore is not a whole word", "[matcher]") {
    REQUIRE_FALSE(text::is_word_boundary(U"the_var", 0, 3));
    REQUIRE_FALSE(text::is_word_boundary(U"var_the", 4, 7));
}

TEST_CASE("separated words are whole words", "[matcher]") {
    REQUIRE(text::is_word_boundary(U"the var", 0, 3));
    REQUIRE(text::is_word_boundary(U"the var", 4, 7));
    REQUIRE(text::is_word_boundary(U"the", 0, 3));
}

TEST_CASE("run_match forwards the tokenizer to the text matcher", "[matcher]") {
    PretendChineseTokenizer fake;
    const auto outcome = matcher::run_match(U"hello world this is filler text", U"world", 0.60,
                                            2.0, 40, 1.0, &fake);
    REQUIRE(outcome.found);
    matcher::TextMatcher direct(U"a", 0.6, 2.0, 40, 1.0, &fake);
    REQUIRE(direct.tokenizer() == &fake);
    matcher::TextMatcher default_matcher(U"a", 0.6, 2.0, 40, 1.0);
    REQUIRE(default_matcher.tokenizer() == &text::english_tokenizer());
}

TEST_CASE("extract_highlight_tokens honours the injected tokenizer", "[matcher]") {
    const auto english = text::extract_highlight_tokens(U"one two three");
    REQUIRE(english == std::vector<std::u32string>{U"one", U"three", U"two"});
    PretendChineseTokenizer fake;
    REQUIRE(text::extract_highlight_tokens(U"one two three", fake) ==
            std::vector<std::u32string>{U"AA", U"BB"});
}

TEST_CASE("is_word_boundary honours the injected tokenizer", "[matcher]") {
    REQUIRE_FALSE(text::is_word_boundary(U"the_var", 0, 3));
    PretendChineseTokenizer fake;
    REQUIRE(text::is_word_boundary(U"the_var", 0, 3, fake));
}

TEST_CASE("is_ascii_word_char honours the injected tokenizer", "[matcher]") {
    REQUIRE(text::is_ascii_word_char(U'a'));
    REQUIRE_FALSE(text::is_ascii_word_char(U'一'));
    PretendChineseTokenizer fake;
    REQUIRE(text::is_ascii_word_char(U'一', fake));
    REQUIRE_FALSE(text::is_ascii_word_char(U'a', fake));
}

TEST_CASE("an exact match scores one under a high threshold", "[matcher]") {
    const std::u32string document = build_document(50);
    for (int chunk_size : {200, 500}) {
        CAPTURE(chunk_size);
        matcher::TextMatcher matcher(document, 0.99, 20.0, chunk_size, 1.0);
        const auto result = matcher.find_best_match(TARGET);
        REQUIRE(result.found());
        REQUIRE(result.text == TARGET);
        REQUIRE(result.similarity == 1.0);
    }
}

TEST_CASE("disjoint chunks fall back to the contiguous span", "[matcher]") {
    const std::u32string text_a = repeat(U"alpha ", 20) + repeat(U"beta ", 20);
    auto matcher = make_matcher(text_a, 50);
    const auto [match, score, end] = matcher.merge_chunk_matches(
        U"alpha beta ", {U"alpha ", U"beta "}, {{0, 6}, {120, 126}});
    REQUIRE(contains(text_a, match));
}

TEST_CASE("tokens include digits and underscores", "[matcher]") {
    REQUIRE(text::extract_highlight_tokens(U"the_var abc123") ==
            std::vector<std::u32string>{U"abc123", U"the_var"});
}

TEST_CASE("curly apostrophes fold onto the ascii one", "[matcher]") {
    REQUIRE(text::normalize_apostrophes(U"don’t") == U"don't");
    REQUIRE(text::extract_highlight_tokens(U"don’t") == std::vector<std::u32string>{U"don't"});
}

TEST_CASE("every coarse start is visited under a tiny quota", "[matcher]") {
    // A text B of a different letter keeps every window below the perfect
    // score, so no early exit can mask an unvisited coarse start.
    params::MatcherParams tuned = params::matcher_params();
    tuned.refine.min_starts = 1;
    tuned.refine.starts_per_coarse = 1;
    matcher::TextMatcher matcher(repeat(U"x", 5000), THRESHOLD, 20.0, 500, 1.0,
                                 &text::english_tokenizer(), &tuned);
    const auto plan = matcher.build_window_plan(100);
    std::vector<int> coarse;
    for (int start = 100; start < 100 + 4 * 41; start += 4) {
        coarse.push_back(start);
    }
    const auto [state, timed_out] =
        matcher.refine_candidates(repeat(U"y", 100), 0, plan, {100}, coarse,
                                  std::chrono::steady_clock::now(), 10.0);
    REQUIRE_FALSE(timed_out);
    // One window per coarse start: 41 evaluations across 41 starts means the
    // quota never let an early start starve a later one.
    REQUIRE(state.evaluated_windows == static_cast<int>(coarse.size()));
}

TEST_CASE("a spent budget inside the length loop reports a timeout", "[matcher]") {
    auto matcher = make_matcher(repeat(U"x", 500), 200);
    const auto plan = matcher.build_window_plan(50);
    matcher::TextMatcher::WindowSearch state;
    const auto [perfect, timed_out] = matcher.score_window_at_start(
        repeat(U"x", 50), 0, plan, {50}, state,
        std::chrono::steady_clock::now() - std::chrono::seconds(1), 0.5);
    REQUIRE_FALSE(perfect);
    REQUIRE(timed_out);
    REQUIRE(state.evaluated_windows == 0);
}

TEST_CASE("a miss is the canonical failure shape", "[matcher]") {
    const auto miss = matcher::MatchResult::miss(1.5);
    REQUIRE_FALSE(miss.found());
    REQUIRE(miss.text.empty());
    REQUIRE(miss.similarity == 0.0);
    REQUIRE(miss.end_index == -1);
    REQUIRE(miss.elapsed == 1.5);
}

TEST_CASE("found follows the end index", "[matcher]") {
    REQUIRE(matcher::MatchResult{U"abc", 0.9, 2, 0.1}.found());
    REQUIRE(matcher::MatchResult{U"a", 1.0, 0, 0.1}.found());
    REQUIRE_FALSE(matcher::MatchResult{U"", 0.0, -1, 0.1}.found());
}

namespace {

const std::u32string SENTINEL = U"no match text";
const std::u32string HARBOUR =
    U"The harbour is quiet in winter and the ferry waits for nobody. ";

void require_miss(matcher::TextMatcher& matcher, const std::u32string& text_b) {
    const auto result = matcher.find_best_match(text_b);
    REQUIRE_FALSE(result.found());
    REQUIRE(result.text.empty());
    REQUIRE(result.similarity == 0.0);
    REQUIRE(result.end_index == -1);
}

}  // namespace

TEST_CASE("a chunked run without a match reports a miss", "[matcher]") {
    auto matcher = make_matcher(repeat(HARBOUR, 40), 50);
    require_miss(matcher, repeat(U"1234567890", 24));
}

TEST_CASE("a single block run without a match reports a miss", "[matcher]") {
    auto matcher = make_matcher(repeat(HARBOUR, 40), 500);
    require_miss(matcher, U"1234567890");
}

TEST_CASE("empty text b reports a miss", "[matcher]") {
    auto matcher = make_matcher(repeat(HARBOUR, 40), 500);
    require_miss(matcher, U"");
}

TEST_CASE("empty text a reports a miss", "[matcher]") {
    auto matcher = make_matcher(U"", 100);
    require_miss(matcher, U"1234567890");
}

TEST_CASE("text a holding the old sentinel is a match not a miss", "[matcher]") {
    const std::u32string filler = U"The harbour is quiet in winter. ";
    auto matcher = make_matcher(repeat(filler, 10) + SENTINEL + repeat(filler, 10), 500);
    const auto result = matcher.find_best_match(SENTINEL);
    REQUIRE(result.found());
    REQUIRE(contains(result.text, SENTINEL));
    REQUIRE(result.end_index > -1);
}

TEST_CASE("a spent budget stops the chunked walk before any window", "[matcher]") {
    const std::u32string text_a = repeat(HARBOUR, 60);
    const std::u32string text_b = text_a.substr(0, 1200);
    matcher::TextMatcher matcher(text_a, THRESHOLD, 0.0, 100, 1.0);
    const auto result = matcher.find_best_match(text_b);
    REQUIRE_FALSE(result.found());
    REQUIRE(result.text.empty());
    REQUIRE(matcher.get_last_window_report().empty());
}

TEST_CASE("a spent budget stops a single block run too", "[matcher]") {
    matcher::TextMatcher matcher(repeat(HARBOUR, 60), THRESHOLD, 0.0, 500, 1.0);
    const auto result = matcher.find_best_match(U"quiet in winter");
    REQUIRE_FALSE(result.found());
    REQUIRE(result.text.empty());
}