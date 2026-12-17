#include "controller.hpp"

#include <cstdio>

namespace controller {
namespace {

std::string format3(double value) {
    char buffer[64];
    std::snprintf(buffer, sizeof(buffer), "%.3f", value);
    return buffer;
}

std::string status_line(const std::string& headline, const std::string& similarity,
                        const matcher::MatchOutcome& outcome) {
    std::string line = "Status: " + headline + " " + similarity +
                       ", Time: " + format3(outcome.elapsed) + "s";
    if (!outcome.window_report.empty()) {
        return line + " | " + outcome.window_report;
    }
    return line;
}

std::string share(const matcher::MatchOutcome& outcome, bool auto_paste_enabled,
                  const std::function<void(const std::u32string&)>& copy_text,
                  const std::function<bool()>& paste) {
    if (outcome.match.empty()) {
        return "";
    }
    copy_text(outcome.match);
    if (!auto_paste_enabled) {
        return " Auto-copied to clipboard.";
    }
    if (paste()) {
        return " Auto-copied and auto-pasted.";
    }
    return " Auto-copied; auto-paste failed/unsupported.";
}

}  // namespace

MatchPresentation present(const matcher::MatchOutcome& outcome, double similarity_threshold,
                          bool auto_paste_enabled,
                          const std::function<void(const std::u32string&)>& copy_text,
                          const std::function<bool()>& paste) {
    if (!outcome.found || outcome.similarity < similarity_threshold) {
        return MatchPresentation{false, text::utf8_decode_lossy(NO_MATCH_RESULT_TEXT),
                                 status_line("No match found.",
                                             "Best similarity: " + format3(outcome.similarity),
                                             outcome)};
    }
    const std::string headline =
        "Match successful!" + share(outcome, auto_paste_enabled, copy_text, paste);
    return MatchPresentation{true, outcome.match,
                             status_line(headline, "Similarity: " + format3(outcome.similarity),
                                         outcome)};
}

}  // namespace controller