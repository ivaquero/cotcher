// Regenerate the matcher regression golden (tests/fixtures/contract.toml)
// from the C++ TextMatcher. The contract suite replays these cases and must
// reproduce found / similarity / end_index / match / window_report exactly
// (elapsed is machine-dependent and excluded).
//
// Run:  gen_contract_fixtures [output_path]

#include <charconv>
#include <cstdio>
#include <filesystem>
#include <string>
#include <vector>

#include "matcher.hpp"

namespace {

const std::u32string FILLER =
    U"The quick brown fox jumps over the lazy dog while the afternoon sun drifts "
    U"slowly across the empty courtyard and nobody in the house says a word. ";
const std::u32string TARGET =
    U"Cotcher matches the clipboard text against a reference document and shows "
    U"the most similar passage it can find inside that document, highlighting "
    U"every shared English word in bold red.";
const std::u32string SENTENCE = U"The quick brown fox jumps over. ";
const std::u32string HARBOUR =
    U"The harbour is quiet in winter and the ferry waits for nobody. ";
const std::u32string NOTES =
    U"Chapter notes and assorted remarks about the harbour, the tide tables "
    U"and the ferry schedule fill this paragraph with material that repeats "
    U"nowhere at all in the rest of the document. ";
const std::u32string PASSAGE =
    U"The reasoning behind the decision was written down at length: the "
    U"reference document holds every passage the user has collected so far, "
    U"and the clipboard text is compared against all of it to surface the "
    U"closest match. ";
const std::u32string CLOSING =
    U"After the passage above the document merely trails off with a few "
    U"closing remarks that carry no further information of any kind. ";
const std::u32string ECHO =
    U"Cotcher matches the clipboard text against a reference document and then "
    U"highlights every shared English word in bold red. ";

std::u32string repeat(const std::u32string& unit, int times) {
    std::u32string out;
    out.reserve(unit.size() * static_cast<std::size_t>(times));
    for (int i = 0; i < times; ++i) {
        out += unit;
    }
    return out;
}

std::u32string fill_prefix(int length, int extra) {
    const int times = length / static_cast<int>(FILLER.size()) + extra;
    return repeat(FILLER, times).substr(0, static_cast<std::size_t>(length));
}

std::u32string build_document(int percent, int length) {
    const int head_length = length * percent / 100;
    const std::u32string head = fill_prefix(head_length, 1);
    const std::u32string tail = fill_prefix(length - head_length, 2);
    return head + TARGET + tail;
}

void append_utf8(std::string& out, char32_t ch) {
    if (ch < 0x80) {
        out += static_cast<char>(ch);
    } else if (ch < 0x800) {
        out += static_cast<char>(0xC0 | (ch >> 6));
        out += static_cast<char>(0x80 | (ch & 0x3F));
    } else if (ch < 0x10000) {
        out += static_cast<char>(0xE0 | (ch >> 12));
        out += static_cast<char>(0x80 | ((ch >> 6) & 0x3F));
        out += static_cast<char>(0x80 | (ch & 0x3F));
    } else {
        out += static_cast<char>(0xF0 | (ch >> 18));
        out += static_cast<char>(0x80 | ((ch >> 12) & 0x3F));
        out += static_cast<char>(0x80 | ((ch >> 6) & 0x3F));
        out += static_cast<char>(0x80 | (ch & 0x3F));
    }
}

// A TOML basic string with the same escape set as json.dumps(ensure_ascii=False):
// raw Unicode is legal, control characters become \uXXXX.
std::string q(const std::u32string& text) {
    std::string out = "\"";
    char hexbuf[8];
    for (char32_t ch : text) {
        switch (ch) {
        case U'"': out += "\\\""; break;
        case U'\\': out += "\\\\"; break;
        case U'\b': out += "\\b"; break;
        case U'\f': out += "\\f"; break;
        case U'\n': out += "\\n"; break;
        case U'\r': out += "\\r"; break;
        case U'\t': out += "\\t"; break;
        default:
            if (ch < 0x20) {
                std::snprintf(hexbuf, sizeof(hexbuf), "\\u%04x", static_cast<unsigned>(ch));
                out += hexbuf;
            } else {
                append_utf8(out, ch);
            }
        }
    }
    out += "\"";
    return out;
}

// Shortest round-trip form, always carrying a decimal point like Python's
// float repr (1 -> "1.0"), so the golden stays byte-stable.
std::string float_str(double value) {
    char buf[64];
    const auto res = std::to_chars(buf, buf + sizeof(buf), value);
    std::string s(buf, res.ptr);
    if (s.find_first_of(".eE") == std::string::npos) {
        s += ".0";
    }
    return s;
}

std::string bool_str(bool value) {
    return value ? "true" : "false";
}

struct Case {
    std::string name;
    bool is_doc = false;
    int doc_percent = 0;
    int doc_length = 0;
    std::u32string text_a;
    std::u32string text_b;
    double threshold = 0.8;
    double time = 20.0;
    int chunk = 100;
    double scale = 1.0;
    bool from_last = true;
};

std::vector<Case> build_cases() {
    std::vector<Case> cases;
    const auto add = [&](std::string name, std::u32string text_a, std::u32string text_b,
                         double threshold = 0.8, int chunk = 100, double scale = 1.0,
                         bool from_last = true) {
        Case c;
        c.name = std::move(name);
        c.text_a = std::move(text_a);
        c.text_b = std::move(text_b);
        c.threshold = threshold;
        c.chunk = chunk;
        c.scale = scale;
        c.from_last = from_last;
        cases.push_back(std::move(c));
    };
    const auto add_doc = [&](std::string name, int percent, int length, std::u32string text_b,
                             double threshold = 0.8, int chunk = 100, double scale = 1.0,
                             bool from_last = true) {
        Case c;
        c.name = std::move(name);
        c.is_doc = true;
        c.doc_percent = percent;
        c.doc_length = length;
        c.text_b = std::move(text_b);
        c.threshold = threshold;
        c.chunk = chunk;
        c.scale = scale;
        c.from_last = from_last;
        cases.push_back(std::move(c));
    };

    add("exact-small", U"hello world", U"hello world");
    add("exact-high-threshold", repeat(U"a ", 50) + U"hello world" + repeat(U" b ", 50),
        U"hello world", 0.99);
    add("case-difference", U"Hello World", U"hello world");
    add("typo-fuzzy", U"the quick brown fox jumps over the lazy dog",
        U"the quikc brown fox jumps over the lazy dog");
    add("empty-b", U"some reference text", U"");
    add("empty-a", U"", U"some query");
    add("disjoint-single", repeat(HARBOUR, 10), U"1234567890", 0.8, 500);
    add("sentinel-is-a-match", repeat(U"filler. ", 10) + U"no match text" + repeat(U" filler.", 10),
        U"no match text", 0.8, 500);
    add("contraction-and-punct", U"He said don't go! Then he left.", U"don't go!", 0.8, 500);
    add("underscore-token", U"call the_var now and see", U"the_var", 0.8, 500);
    add("leading-spaces-lstrip", U"alpha beta gamma", U" beta", 0.8, 500);

    for (int percent : {5, 50, 95}) {
        for (int chunk : {50, 80, 120, 150}) {
            add_doc("matrix-p" + std::to_string(percent) + "-c" + std::to_string(chunk),
                    percent, 20000, TARGET, 0.8, chunk);
        }
    }
    for (int chunk : {200, 500}) {
        add_doc("single-block-c" + std::to_string(chunk), 50, 20000, TARGET, 0.99, chunk);
    }
    for (double scale : {0.5, 2.0}) {
        add_doc("width-scale-" + float_str(scale), 50, 20000, TARGET, 0.8, 100, scale);
    }
    add_doc("from-last-false", 50, 20000, TARGET, 0.8, 100, 1.0, false);

    for (int chunk : {60, 128}) {
        add("repeated-c" + std::to_string(chunk), repeat(SENTENCE, 12), repeat(SENTENCE, 6),
            0.8, chunk);
    }
    for (int chunk : {60, 100, 200}) {
        add("duplicate-passage-c" + std::to_string(chunk),
            repeat(NOTES, 20) + PASSAGE + repeat(NOTES, 40) + PASSAGE + CLOSING, PASSAGE,
            0.8, chunk);
    }
    for (int chunk : {60, 100, 120}) {
        add("echoing-tail-c" + std::to_string(chunk), repeat(ECHO, 20) + TARGET + repeat(ECHO, 40),
            TARGET, 0.8, chunk);
    }

    add("disjoint-chunked", repeat(HARBOUR, 40), repeat(U"1234567890", 24), 0.8, 50);
    add("no-match-text", repeat(HARBOUR, 40), U"completely unrelated vocabulary here", 0.8, 500);

    return cases;
}

}  // namespace

int main(int argc, char* argv[]) {
    const std::filesystem::path out_path =
        argc > 1 ? std::filesystem::path(argv[1])
                 : std::filesystem::path(COTCHER_ASSET_DIR) / "tests" / "fixtures" / "contract.toml";

    std::string out;
    out += "# Generated by gen_contract_fixtures (C++); do not edit by hand.\n";
    out += "# The C++ matcher must reproduce every expected field exactly.\n\n";
    out += "[constants]\n";
    out += "filler = " + q(FILLER) + "\n";
    out += "target = " + q(TARGET) + "\n\n";

    const auto cases = build_cases();
    for (const auto& c : cases) {
        const std::u32string text_a =
            c.is_doc ? build_document(c.doc_percent, c.doc_length) : c.text_a;
        matcher::TextMatcher matcher(text_a, c.threshold, c.time, c.chunk, c.scale);
        const matcher::MatchResult result = matcher.find_best_match(c.text_b, c.from_last);
        const std::string report = matcher.get_last_window_report();

        out += "[[case]]\n";
        out += "name = " + q(std::u32string(c.name.begin(), c.name.end())) + "\n";
        if (c.is_doc) {
            out += "doc_percent = " + std::to_string(c.doc_percent) + "\n";
            out += "doc_length = " + std::to_string(c.doc_length) + "\n";
        } else {
            out += "text_a = " + q(text_a) + "\n";
        }
        out += "text_b = " + q(c.text_b) + "\n";
        out += "similarity_threshold = " + float_str(c.threshold) + "\n";
        out += "time_threshold = " + float_str(c.time) + "\n";
        out += "chunk_size = " + std::to_string(c.chunk) + "\n";
        out += "window_width_scale = " + float_str(c.scale) + "\n";
        out += "start_from_last_pos = " + bool_str(c.from_last) + "\n";
        out += "expected_found = " + bool_str(result.found()) + "\n";
        out += "expected_similarity = " + float_str(result.similarity) + "\n";
        out += "expected_end_index = " + std::to_string(result.end_index) + "\n";
        out += "expected_match = " + q(result.text) + "\n";
        out += "expected_report = " + q(std::u32string(report.begin(), report.end())) + "\n\n";
    }
    // Python's "\n".join ends with a single newline after the last report line.
    if (!out.empty() && out.back() == '\n') {
        out.pop_back();
    }

    std::filesystem::create_directories(out_path.parent_path());
    std::FILE* file = std::fopen(out_path.string().c_str(), "wb");
    if (!file) {
        std::fprintf(stderr, "cannot open %s\n", out_path.string().c_str());
        return 1;
    }
    std::fwrite(out.data(), 1, out.size(), file);
    std::fclose(file);
    std::printf("wrote %zu cases to %s\n", cases.size(), out_path.string().c_str());
    return 0;
}