#pragma once

#include <chrono>
#include <optional>
#include <string>
#include <tuple>
#include <utility>
#include <vector>

#include "params.hpp"
#include "text.hpp"

namespace matcher {

struct WindowPlan {
    int core_min_length;
    int core_mid_length;
    int core_max_length;
    int opened_min_length;
    int opened_mid_length;
    int opened_max_length;
    int extra_length;
    int coarse_stride;
    int refine_radius;
    int length_step;
};

struct ChunkDebug {
    int text_b_length;
    int core_min;
    int core_mid;
    int core_max;
    int opened_min;
    int opened_mid;
    int opened_max;
    int coarse_stride;
    int coarse_candidates;
    int candidate_lengths;
    int evaluated_windows;
};

struct WindowDebug {
    int chunk_count;
    int core_min;
    int core_max;
    int opened_min;
    int opened_max;
    int coarse_candidates;
    int evaluated_windows;
    std::vector<ChunkDebug> chunk_debugs;
};

struct MatchResult {
    std::u32string text;
    double similarity = 0.0;
    int end_index = -1;
    double elapsed = 0.0;

    bool found() const { return end_index >= 0; }
    static MatchResult miss(double elapsed);
};

struct MatchOutcome {
    std::u32string text_b;
    std::u32string match;
    double similarity;
    double elapsed;
    std::string window_report;
    bool found;
};

class TextMatcher {
public:
    using Clock = std::chrono::steady_clock;

    TextMatcher(std::u32string text_a, double similarity_threshold, double time_threshold,
                int chunk_size, double candidate_window_width_scale = 1.0,
                const text::Tokenizer* tokenizer = &text::english_tokenizer(),
                const params::MatcherParams* params = nullptr);

    MatchResult find_best_match(const std::u32string& text_b, bool start_from_last_pos = true);
    std::string get_last_window_report() const;
    const text::Tokenizer* tokenizer() const { return tokenizer_; }

    // Forward cursor; public so white-box tests can pin the advance policy.
    int last_search_end_pos = 0;
    void advance_search_position(int search_start_pos, int best_core_end, int best_position);

    WindowPlan build_window_plan(int text_b_length) const;

    struct WindowSearch {
        std::u32string match;
        double similarity = 0.0;
        int position = -1;
        int opened_start = -1;
        int opened_end = -1;
        int core_end = -1;
        int evaluated_windows = 0;
    };

    // White-box seams: the Python tests pin these directly.
    std::tuple<std::u32string, double, int> merge_chunk_matches(
        const std::u32string& text_b, const std::vector<std::u32string>& matched_chunks,
        const std::vector<std::pair<int, int>>& chunk_ranges) const;
    std::pair<WindowSearch, bool> refine_candidates(const std::u32string& text_b,
                                                    int search_start_pos, const WindowPlan& plan,
                                                    const std::vector<int>& candidate_lengths,
                                                    const std::vector<int>& coarse_starts,
                                                    Clock::time_point start_time,
                                                    double timeout_limit) const;
    std::pair<bool, bool> score_window_at_start(const std::u32string& text_b, int window_start,
                                                const WindowPlan& plan,
                                                const std::vector<int>& candidate_lengths,
                                                WindowSearch& state, Clock::time_point start_time,
                                                double timeout_limit) const;

private:
    struct ChunkWalk {
        std::vector<std::u32string> matched;
        std::vector<std::pair<int, int>> ranges;
        std::vector<double> similarities;
        int last_end_pos = -1;
        std::vector<ChunkDebug> debugs;
        std::optional<double> aborted_at;
    };

    bool is_timeout(Clock::time_point start_time, double timeout_limit) const;
    std::tuple<int, int, int> window_bounds(int window_start, int core_length,
                                            int extra_length) const;
    std::pair<std::u32string, int> make_window(int window_start, int core_length,
                                               int extra_length) const;
    std::vector<int> build_length_candidates(const WindowPlan& plan) const;
    std::pair<std::vector<int>, bool> collect_coarse_starts(const std::u32string& text_b,
                                                            int search_start_pos,
                                                            const WindowPlan& plan,
                                                            Clock::time_point start_time,
                                                            double timeout_limit) const;
    double calculate_similarity(const std::u32string& text_b, const std::u32string& window_text,
                                double best_similarity) const;
    bool is_token_join(int left_index, int right_index) const;
    int extend_trailing_punctuation(int start, int end) const;
    std::pair<int, int> snap_to_word_boundaries(int start, int end) const;
    std::tuple<std::u32string, int, int> recover_missing_edges(const std::u32string& text_b,
                                                               int match_start, int match_end) const;
    double score_full_match_candidate(const std::u32string& text_b,
                                      const std::u32string& candidate_text) const;
    ChunkDebug build_single_debug(int text_b_length, const WindowPlan& plan, int coarse_candidates,
                                  int evaluated_windows, int candidate_lengths) const;
    void store_last_debug(const std::vector<ChunkDebug>& chunk_debugs);
    std::pair<std::u32string, int> finalize_best(const std::u32string& text_b,
                                                 int search_start_pos, WindowSearch& state);
    std::pair<MatchResult, std::optional<ChunkDebug>> find_best_match_single(
        const std::u32string& text_b, bool start_from_last_pos,
        std::optional<double> timeout_limit);
    ChunkWalk walk_chunks(const std::vector<std::u32string>& text_b_chunks,
                          bool start_from_last_pos, Clock::time_point start_time);

    std::u32string text_a_;
    double similarity_threshold_;
    double time_threshold_;
    int chunk_size_;
    double width_scale_;
    const text::Tokenizer* tokenizer_;
    params::MatcherParams params_;
    std::optional<WindowDebug> last_match_debug_;
};

MatchOutcome run_match(const std::u32string& text_a, const std::u32string& text_b,
                       double similarity_threshold, double time_threshold, int chunk_size,
                       double window_width_scale,
                       const text::Tokenizer* tokenizer = &text::english_tokenizer());

}  // namespace matcher