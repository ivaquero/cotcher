#include "text.hpp"

#include <algorithm>
#include <set>

#include "params.hpp"

namespace text {
namespace {

bool ascii_word_char(char32_t ch) {
    return ch < 0x80 && ((ch >= U'A' && ch <= U'Z') || (ch >= U'a' && ch <= U'z') ||
                         (ch >= U'0' && ch <= U'9') || ch == U'_');
}

void append_utf8(std::string& out, char32_t cp) {
    if (cp < 0x80) {
        out.push_back(static_cast<char>(cp));
    } else if (cp < 0x800) {
        out.push_back(static_cast<char>(0xC0 | (cp >> 6)));
        out.push_back(static_cast<char>(0x80 | (cp & 0x3F)));
    } else if (cp < 0x10000) {
        out.push_back(static_cast<char>(0xE0 | (cp >> 12)));
        out.push_back(static_cast<char>(0x80 | ((cp >> 6) & 0x3F)));
        out.push_back(static_cast<char>(0x80 | (cp & 0x3F)));
    } else {
        out.push_back(static_cast<char>(0xF0 | (cp >> 18)));
        out.push_back(static_cast<char>(0x80 | ((cp >> 12) & 0x3F)));
        out.push_back(static_cast<char>(0x80 | ((cp >> 6) & 0x3F)));
        out.push_back(static_cast<char>(0x80 | (cp & 0x3F)));
    }
}

}  // namespace

bool utf8_decode(std::string_view bytes, std::u32string& out) {
    std::size_t i = 0;
    while (i < bytes.size()) {
        auto lead = static_cast<unsigned char>(bytes[i]);
        char32_t cp = 0;
        int extra = 0;
        char32_t minimum = 0;
        if (lead < 0x80) {
            cp = lead;
        } else if ((lead & 0xE0) == 0xC0) {
            cp = lead & 0x1F;
            extra = 1;
            minimum = 0x80;
        } else if ((lead & 0xF0) == 0xE0) {
            cp = lead & 0x0F;
            extra = 2;
            minimum = 0x800;
        } else if ((lead & 0xF8) == 0xF0) {
            cp = lead & 0x07;
            extra = 3;
            minimum = 0x10000;
        } else {
            return false;
        }
        if (i + static_cast<std::size_t>(extra) >= bytes.size()) {
            return false;
        }
        for (int k = 1; k <= extra; ++k) {
            auto cont = static_cast<unsigned char>(bytes[i + k]);
            if ((cont & 0xC0) != 0x80) {
                return false;
            }
            cp = (cp << 6) | (cont & 0x3F);
        }
        if (cp < minimum || cp > 0x10FFFF || (cp >= 0xD800 && cp <= 0xDFFF)) {
            return false;
        }
        out.push_back(cp);
        i += static_cast<std::size_t>(extra) + 1;
    }
    return true;
}

std::u32string utf8_decode_lossy(std::string_view bytes) {
    std::u32string out;
    std::size_t i = 0;
    while (i < bytes.size()) {
        std::size_t start = i;
        std::u32string one;
        // Try to decode a single code point starting here; on any failure emit
        // one replacement character and advance one byte (Python's semantics).
        auto lead = static_cast<unsigned char>(bytes[i]);
        int extra = lead < 0x80 ? 0 : (lead & 0xE0) == 0xC0 ? 1
                                    : (lead & 0xF0) == 0xE0 ? 2
                                    : (lead & 0xF8) == 0xF0 ? 3
                                                            : -1;
        bool ok = extra >= 0 && i + static_cast<std::size_t>(extra) < bytes.size();
        if (ok) {
            std::string_view piece = bytes.substr(i, static_cast<std::size_t>(extra) + 1);
            ok = utf8_decode(piece, one) && one.size() == 1;
        }
        if (ok) {
            out.push_back(one[0]);
            i += static_cast<std::size_t>(extra) + 1;
        } else {
            out.push_back(0xFFFD);
            i = start + 1;
        }
    }
    return out;
}

std::string utf8_encode(const std::u32string& text) {
    std::string out;
    out.reserve(text.size());
    for (char32_t cp : text) {
        append_utf8(out, cp);
    }
    return out;
}

bool utf16_decode(const char16_t* units, std::size_t count, std::u32string& out) {
    std::size_t i = 0;
    while (i < count) {
        char16_t unit = units[i];
        if (unit >= 0xD800 && unit <= 0xDBFF) {
            if (i + 1 >= count) {
                return false;
            }
            char16_t low = units[i + 1];
            if (low < 0xDC00 || low > 0xDFFF) {
                return false;
            }
            out.push_back(0x10000 + ((static_cast<char32_t>(unit) - 0xD800) << 10) +
                          (static_cast<char32_t>(low) - 0xDC00));
            i += 2;
        } else if (unit >= 0xDC00 && unit <= 0xDFFF) {
            return false;
        } else {
            out.push_back(unit);
            i += 1;
        }
    }
    return true;
}

std::u32string normalize_apostrophes(const std::u32string& text,
                                     const std::u32string& apostrophe_chars) {
    std::u32string out = text;
    for (char32_t& ch : out) {
        if (apostrophe_chars.find(ch) != std::u32string::npos) {
            ch = U'\'';
        }
    }
    return out;
}

std::u32string normalize_apostrophes(const std::u32string& text) {
    return normalize_apostrophes(text, params::matcher_params().recovery.apostrophe_chars);
}

EnglishTokenizer::EnglishTokenizer()
    : EnglishTokenizer(params::matcher_params().recovery.apostrophe_chars,
                       params::matcher_params().recovery.trailing_punctuation) {}

EnglishTokenizer::EnglishTokenizer(std::u32string apostrophe_chars,
                                   std::u32string trailing_punctuation)
    : apostrophes_(std::move(apostrophe_chars)),
      trailing_(std::move(trailing_punctuation)) {}

bool EnglishTokenizer::is_word_char(char32_t ch) const {
    return ascii_word_char(ch);
}

bool EnglishTokenizer::is_apostrophe(char32_t ch) const {
    return apostrophes_.find(ch) != std::u32string::npos;
}

bool EnglishTokenizer::is_trailing_punctuation(char32_t ch) const {
    return trailing_.find(ch) != std::u32string::npos;
}

bool EnglishTokenizer::is_boundary(const std::u32string& text, int start, int end) const {
    bool left_ok = start <= 0 || !is_word_char(text[start - 1]);
    bool right_ok = end >= static_cast<int>(text.size()) || !is_word_char(text[end]);
    return left_ok && right_ok;
}

std::vector<std::u32string> EnglishTokenizer::extract_tokens(const std::u32string& text) const {
    // Mirrors [A-Za-z0-9_]+(?:'[A-Za-z0-9_]+)? on the apostrophe-normalised text.
    const std::u32string normalized = normalize_apostrophes(text, apostrophes_);
    std::vector<std::u32string> tokens;
    const int n = static_cast<int>(normalized.size());
    int i = 0;
    while (i < n) {
        if (!ascii_word_char(normalized[i])) {
            ++i;
            continue;
        }
        const int start = i;
        while (i < n && ascii_word_char(normalized[i])) {
            ++i;
        }
        if (i + 1 < n && normalized[i] == U'\'' && ascii_word_char(normalized[i + 1])) {
            ++i;
            while (i < n && ascii_word_char(normalized[i])) {
                ++i;
            }
        }
        tokens.push_back(normalized.substr(start, i - start));
    }
    return tokens;
}

const EnglishTokenizer& english_tokenizer() {
    static const EnglishTokenizer instance;
    return instance;
}

bool is_ascii_word_char(char32_t ch, const Tokenizer& tokenizer) {
    return tokenizer.is_word_char(ch);
}

bool is_word_boundary(const std::u32string& text, int start, int end, const Tokenizer& tokenizer) {
    return tokenizer.is_boundary(text, start, end);
}

std::vector<std::u32string> extract_highlight_tokens(const std::u32string& text,
                                                     const Tokenizer& tokenizer) {
    std::set<std::u32string> unique;
    for (const auto& token : tokenizer.extract_tokens(text)) {
        if (token.size() > 1) {
            unique.insert(token);
        }
    }
    return {unique.begin(), unique.end()};
}

}  // namespace text