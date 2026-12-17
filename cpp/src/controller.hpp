#pragma once

#include <functional>
#include <string>

#include "matcher.hpp"

namespace controller {

inline constexpr const char* NO_MATCH_RESULT_TEXT = "No sufficiently similar match found";

struct MatchPresentation {
    bool matched;
    std::u32string result_text;
    std::string status_text;
};

// Judgement and side effects between a finished match and the window; the
// clipboard write and the paste injection arrive as callbacks so this layer
// holds no reference back to the UI and needs no event loop to test.
MatchPresentation present(const matcher::MatchOutcome& outcome, double similarity_threshold,
                          bool auto_paste_enabled,
                          const std::function<void(const std::u32string&)>& copy_text,
                          const std::function<bool()>& paste);

}  // namespace controller