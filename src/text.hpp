#pragma once

#include <cstddef>
#include <string>
#include <string_view>
#include <vector>

namespace text {

// Strict UTF-8 -> UTF-32; false on malformed input (out is left partial).
bool utf8_decode(std::string_view bytes, std::u32string& out);
// UTF-8 with U+FFFD replacement; always succeeds.
std::u32string utf8_decode_lossy(std::string_view bytes);
std::string utf8_encode(const std::u32string& text);
// Strict UTF-16 code units -> UTF-32; false on a broken surrogate pair.
bool utf16_decode(const char16_t* units, std::size_t count, std::u32string& out);

// The "what counts as a word" policy shared by the matcher and the UI.
class Tokenizer {
public:
    virtual ~Tokenizer() = default;
    virtual bool is_word_char(char32_t ch) const = 0;
    virtual bool is_apostrophe(char32_t ch) const = 0;
    virtual bool is_trailing_punctuation(char32_t ch) const = 0;
    virtual bool is_boundary(const std::u32string& text, int start, int end) const = 0;
    virtual std::vector<std::u32string> extract_tokens(const std::u32string& text) const = 0;
};

// Fold every apostrophe form onto ASCII "'" without changing length or indices.
std::u32string normalize_apostrophes(const std::u32string& text,
                                     const std::u32string& apostrophe_chars);
std::u32string normalize_apostrophes(const std::u32string& text);

class EnglishTokenizer : public Tokenizer {
public:
    EnglishTokenizer();
    EnglishTokenizer(std::u32string apostrophe_chars, std::u32string trailing_punctuation);

    bool is_word_char(char32_t ch) const override;
    bool is_apostrophe(char32_t ch) const override;
    bool is_trailing_punctuation(char32_t ch) const override;
    bool is_boundary(const std::u32string& text, int start, int end) const override;
    std::vector<std::u32string> extract_tokens(const std::u32string& text) const override;

private:
    std::u32string apostrophes_;
    std::u32string trailing_;
};

const EnglishTokenizer& english_tokenizer();

bool is_ascii_word_char(char32_t ch, const Tokenizer& tokenizer = english_tokenizer());
bool is_word_boundary(const std::u32string& text, int start, int end,
                      const Tokenizer& tokenizer = english_tokenizer());
// Sorted, de-duplicated tokens longer than one character.
std::vector<std::u32string> extract_highlight_tokens(
    const std::u32string& text, const Tokenizer& tokenizer = english_tokenizer());

}  // namespace text