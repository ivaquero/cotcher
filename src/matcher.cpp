#include "matcher.hpp"

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <functional>
#include <queue>
#include <set>

#include <rapidfuzz/fuzz.hpp>

namespace matcher {
namespace {

double elapsed_seconds(std::chrono::steady_clock::time_point start) {
    return std::chrono::duration<double>(std::chrono::steady_clock::now() - start).count();
}

double w_ratio(const std::u32string& a, const std::u32string& b) {
    return rapidfuzz::fuzz::WRatio(a, b);
}

double ratio(const std::u32string& a, const std::u32string& b) {
    return rapidfuzz::fuzz::ratio(a, b);
}

double partial_ratio(const std::u32string& a, const std::u32string& b) {
    return rapidfuzz::fuzz::partial_ratio(a, b);
}

}  // namespace

MatchResult MatchResult::miss(double elapsed) {
    return MatchResult{U"", 0.0, -1, elapsed};
}

TextMatcher::TextMatcher(std::u32string text_a, double similarity_threshold, double time_threshold,
                         int chunk_size, double candidate_window_width_scale,
                         const text::Tokenizer* tokenizer, const params::MatcherParams* params)
    : text_a_(std::move(text_a)),
      similarity_threshold_(similarity_threshold),
      time_threshold_(time_threshold),
      chunk_size_(std::max(1, chunk_size)),
      width_scale_(std::max(params ? params->window.min_scale
                                   : params::matcher_params().window.min_scale,
                          candidate_window_width_scale)),
      tokenizer_(tokenizer),
      params_(params ? *params : params::matcher_params()) {}

WindowPlan TextMatcher::build_window_plan(int text_b_length) const {
    const double base_min_ratio = params_.window.base_min_ratio;
    const double base_max_ratio = params_.window.base_max_ratio;
    const double center_ratio = (base_min_ratio + base_max_ratio) / 2.0;
    const double half_width = (base_max_ratio - base_min_ratio) / 2.0 * width_scale_;
    const double min_ratio = std::max(params_.window.min_ratio_floor, center_ratio - half_width);
    const double max_ratio =
        std::max(min_ratio + params_.window.min_ratio_span, center_ratio + half_width);

    const int core_min = std::max(1, static_cast<int>(text_b_length * min_ratio));
    const int core_max = std::max(core_min, static_cast<int>(text_b_length * max_ratio));
    const int core_mid = std::max(core_min, std::min(core_max, text_b_length));

    const int extra_length = std::max(params_.context.extension_min,
                                      static_cast<int>(text_b_length * params_.context.extension_ratio));
    const int text_a_length = static_cast<int>(text_a_.size());
    const int sides = params_.context.extension_sides;
    const int opened_min = std::min(text_a_length, core_min + extra_length * sides);
    const int opened_mid = std::min(text_a_length, core_mid + extra_length * sides);
    const int opened_max = std::min(text_a_length, core_max + extra_length * sides);

    const int coarse_stride = std::max(1, core_mid / params_.coarse.stride_divisor);
    const int refine_radius =
        std::max(params_.refine.min_radius, coarse_stride * params_.refine.radius_factor);
    const int length_step =
        std::max(1, (core_max - core_min) / params_.refine.length_step_divisor);

    return WindowPlan{core_min, core_mid, core_max, opened_min, opened_mid, opened_max,
                      extra_length, coarse_stride, refine_radius, length_step};
}

bool TextMatcher::is_timeout(Clock::time_point start_time, double timeout_limit) const {
    return elapsed_seconds(start_time) > timeout_limit;
}

std::tuple<int, int, int> TextMatcher::window_bounds(int window_start, int core_length,
                                                     int extra_length) const {
    // The context window keeps a constant length at the document edges by
    // sliding inward instead of being truncated.
    const int text_len = static_cast<int>(text_a_.size());
    const int core_end = std::min(text_len, window_start + core_length);
    const int opened_length =
        std::min(text_len, core_length + extra_length * params_.context.extension_sides);
    int opened_start = std::max(0, window_start - extra_length);
    int opened_end = std::min(text_len, core_end + extra_length);
    if (opened_end - opened_start < opened_length) {
        if (opened_start == 0) {
            opened_end = std::min(text_len, opened_length);
        } else {
            opened_start = std::max(0, opened_end - opened_length);
        }
    }
    return {opened_start, opened_end, core_end};
}

std::pair<std::u32string, int> TextMatcher::make_window(int window_start, int core_length,
                                                        int extra_length) const {
    const auto [opened_start, opened_end, core_end] =
        window_bounds(window_start, core_length, extra_length);
    return {text_a_.substr(opened_start, opened_end - opened_start), opened_end - 1};
}

std::vector<int> TextMatcher::build_length_candidates(const WindowPlan& plan) const {
    const int range_size = plan.core_max_length - plan.core_min_length;
    if (range_size <= params_.refine.exact_length_enumeration_span) {
        std::vector<int> lengths;
        for (int length = plan.core_min_length; length <= plan.core_max_length; ++length) {
            lengths.push_back(length);
        }
        return lengths;
    }
    std::set<int> candidates = {plan.core_min_length, plan.core_mid_length, plan.core_max_length};
    for (int length = plan.core_min_length; length <= plan.core_max_length;
         length += plan.length_step) {
        candidates.insert(length);
    }
    return {candidates.begin(), candidates.end()};
}

std::pair<std::vector<int>, bool> TextMatcher::collect_coarse_starts(
    const std::u32string& text_b, int search_start_pos, const WindowPlan& plan,
    Clock::time_point start_time, double timeout_limit) const {
    const int text_a_length = static_cast<int>(text_a_.size());
    if (search_start_pos >= text_a_length) {
        return {{}, false};
    }

    const int max_candidates = std::min(
        params_.coarse.max_candidates,
        std::max(params_.coarse.min_candidates,
                 text_a_length / std::max(params_.coarse.span_multiplier,
                                          plan.core_mid_length * params_.coarse.candidates_per_core)));

    // Min-heap on (score, start), mirroring heapq's tuple ordering.
    using Entry = std::pair<double, int>;
    std::vector<Entry> heap;
    const auto greater = std::greater<Entry>{};
    const auto push = [&](double score, int start) {
        heap.emplace_back(score, start);
        std::push_heap(heap.begin(), heap.end(), greater);
    };

    const std::set<int> forced_starts = {
        search_start_pos, std::max(search_start_pos, text_a_length - plan.core_mid_length)};
    for (int forced_start : forced_starts) {
        const auto [window, last] = make_window(forced_start, plan.core_mid_length, plan.extra_length);
        push(w_ratio(text_b, window), forced_start);
    }

    for (int window_start = search_start_pos; window_start < text_a_length;
         window_start += plan.coarse_stride) {
        if (is_timeout(start_time, timeout_limit)) {
            return {{}, true};
        }
        const auto [window, last] = make_window(window_start, plan.core_mid_length, plan.extra_length);
        const double score = w_ratio(text_b, window);
        if (static_cast<int>(heap.size()) < max_candidates) {
            push(score, window_start);
        } else if (score > heap.front().first) {
            std::pop_heap(heap.begin(), heap.end(), greater);
            heap.back() = Entry{score, window_start};
            std::push_heap(heap.begin(), heap.end(), greater);
        }
    }

    // Ascending position order; a tie goes to the earliest position so a later
    // occurrence cannot starve the following chunk of search space.
    std::sort(heap.begin(), heap.end(),
              [](const Entry& a, const Entry& b) { return a.second < b.second; });
    std::vector<int> starts;
    for (const auto& entry : heap) {
        if (starts.empty() || starts.back() != entry.second) {
            starts.push_back(entry.second);
        }
    }
    return {starts, false};
}

double TextMatcher::calculate_similarity(const std::u32string& text_b,
                                         const std::u32string& window_text,
                                         double best_similarity) const {
    const double weighted_score = w_ratio(text_b, window_text);
    const double floor_score = std::max({best_similarity * params_.scoring.percent_scale -
                                             params_.refine.gate_best_slack,
                                         similarity_threshold_ * params_.scoring.percent_scale -
                                             params_.refine.gate_threshold_slack,
                                         params_.refine.gate_absolute_min});
    if (weighted_score < floor_score) {
        return weighted_score / params_.scoring.percent_scale;
    }
    const double ratio_score = ratio(text_b, window_text);
    const double partial_score = partial_ratio(text_b, window_text);
    return (ratio_score * params_.refine.weights.ratio +
            weighted_score * params_.refine.weights.weighted +
            partial_score * params_.refine.weights.partial) /
           params_.scoring.percent_scale;
}

bool TextMatcher::is_token_join(int left_index, int right_index) const {
    const int text_len = static_cast<int>(text_a_.size());
    if (left_index < 0 || right_index >= text_len) {
        return false;
    }
    const char32_t left_char = text_a_[left_index];
    const char32_t right_char = text_a_[right_index];

    if (tokenizer_->is_word_char(left_char) && tokenizer_->is_word_char(right_char)) {
        return true;
    }
    // Keep contractions intact: it|'s, don|'t, I|'m.
    if (tokenizer_->is_apostrophe(left_char) && tokenizer_->is_word_char(right_char)) {
        const char32_t left_prev = left_index - 1 >= 0 ? text_a_[left_index - 1] : U'\0';
        return tokenizer_->is_word_char(left_prev);
    }
    if (tokenizer_->is_apostrophe(right_char) && tokenizer_->is_word_char(left_char)) {
        const char32_t right_next = right_index + 1 < text_len ? text_a_[right_index + 1] : U'\0';
        return tokenizer_->is_word_char(right_next);
    }
    return false;
}

int TextMatcher::extend_trailing_punctuation(int start, int end) const {
    const int text_len = static_cast<int>(text_a_.size());
    if (end <= start || end >= text_len) {
        return end;
    }
    const char32_t prev_char = text_a_[end - 1];
    if (!(tokenizer_->is_word_char(prev_char) || tokenizer_->is_trailing_punctuation(prev_char))) {
        return end;
    }
    int current = end;
    int scanned = 0;
    while (current < text_len && scanned < params_.recovery.punct_scan_max) {
        if (tokenizer_->is_trailing_punctuation(text_a_[current])) {
            ++current;
            ++scanned;
            continue;
        }
        break;
    }
    return current;
}

std::pair<int, int> TextMatcher::snap_to_word_boundaries(int start, int end) const {
    const int text_len = static_cast<int>(text_a_.size());
    start = std::max(0, std::min(start, text_len));
    end = std::max(start, std::min(end, text_len));

    const int max_scan = params_.recovery.edge_scan_max;
    int left_scan = 0;
    while (start > 0 && start < text_len && left_scan < max_scan &&
           is_token_join(start - 1, start)) {
        --start;
        ++left_scan;
    }
    int right_scan = 0;
    while (end > 0 && end < text_len && right_scan < max_scan && is_token_join(end - 1, end)) {
        ++end;
        ++right_scan;
    }
    return {start, end};
}

std::tuple<std::u32string, int, int> TextMatcher::recover_missing_edges(
    const std::u32string& text_b, int match_start, int match_end) const {
    if (match_start < 0 || match_end <= match_start || text_b.empty()) {
        return {U"", match_start, match_end};
    }
    const std::u32string original_text = text_a_.substr(match_start, match_end - match_start);
    if (original_text.empty()) {
        return {U"", match_start, match_end};
    }

    const auto alignment = rapidfuzz::fuzz::partial_ratio_alignment(text_b, original_text);
    const int src_start = static_cast<int>(alignment.src_start);
    const int src_end = static_cast<int>(alignment.src_end);
    const int dest_start = static_cast<int>(alignment.dest_start);
    const int dest_end = static_cast<int>(alignment.dest_end);

    // Anchor on the aligned span: drop noise and restore uncovered head/tail words.
    const int aligned_start = match_start + dest_start;
    const int aligned_end = match_start + dest_end;
    int candidate_start = aligned_start - src_start;
    int candidate_end = aligned_end + (static_cast<int>(text_b.size()) - src_end);

    const int max_expand = std::max(params_.recovery.min_expand,
                                    static_cast<int>(text_b.size() * params_.recovery.expand_ratio));
    candidate_start = std::max(match_start - max_expand, candidate_start);
    candidate_end = std::min(match_end + max_expand, candidate_end);
    candidate_start = std::max(0, candidate_start);
    candidate_end = std::min(static_cast<int>(text_a_.size()), candidate_end);
    std::tie(candidate_start, candidate_end) = snap_to_word_boundaries(candidate_start, candidate_end);
    candidate_end = extend_trailing_punctuation(candidate_start, candidate_end);

    if (candidate_end <= candidate_start) {
        return {original_text, match_start, match_end};
    }
    const std::u32string candidate_text =
        text_a_.substr(candidate_start, candidate_end - candidate_start);
    if (candidate_text.empty()) {
        return {original_text, match_start, match_end};
    }

    const double base_ratio = ratio(text_b, original_text);
    const double candidate_ratio = ratio(text_b, candidate_text);
    const double base_weighted = w_ratio(text_b, original_text);
    const double candidate_weighted = w_ratio(text_b, candidate_text);

    if (candidate_ratio + params_.recovery.score_tolerance < base_ratio &&
        candidate_weighted + params_.recovery.score_tolerance < base_weighted) {
        return {original_text, match_start, match_end};
    }
    return {candidate_text, candidate_start, candidate_end};
}

double TextMatcher::score_full_match_candidate(const std::u32string& text_b,
                                               const std::u32string& candidate_text) const {
    if (text_b.empty() || candidate_text.empty()) {
        return 0.0;
    }
    const double ratio_score = ratio(text_b, candidate_text);
    const double weighted_score = w_ratio(text_b, candidate_text);
    const double partial_score = partial_ratio(text_b, candidate_text);
    return (ratio_score * params_.merge.weights.ratio +
            weighted_score * params_.merge.weights.weighted +
            partial_score * params_.merge.weights.partial) /
           params_.scoring.percent_scale;
}

std::tuple<std::u32string, double, int> TextMatcher::merge_chunk_matches(
    const std::u32string& text_b, const std::vector<std::u32string>& matched_chunks,
    const std::vector<std::pair<int, int>>& chunk_ranges) const {
    std::u32string concat_match;
    for (const auto& chunk : matched_chunks) {
        concat_match += chunk;
    }
    const double concat_score = score_full_match_candidate(text_b, concat_match);
    const int concat_end = chunk_ranges.empty() ? -1 : chunk_ranges.back().second - 1;

    if (chunk_ranges.empty()) {
        return {concat_match, concat_score, concat_end};
    }

    int merged_start = chunk_ranges.front().first;
    int merged_end = chunk_ranges.front().second;
    for (const auto& range : chunk_ranges) {
        merged_start = std::min(merged_start, range.first);
        merged_end = std::max(merged_end, range.second);
    }
    if (merged_end <= merged_start) {
        return {concat_match, concat_score, concat_end};
    }
    std::u32string contiguous_match = text_a_.substr(merged_start, merged_end - merged_start);
    if (contiguous_match.empty()) {
        return {concat_match, concat_score, concat_end};
    }

    int contiguous_end = 0;
    std::tie(contiguous_match, std::ignore, contiguous_end) =
        recover_missing_edges(text_b, merged_start, merged_end);
    const double contiguous_score = score_full_match_candidate(text_b, contiguous_match);
    const int contiguous_last_pos = contiguous_end - 1;

    // Only keep the concat branch when the joined text really occurs in text A.
    if (contiguous_match.empty() || concat_match.empty() ||
        text_a_.find(concat_match) == std::u32string::npos) {
        return {contiguous_match, contiguous_score, contiguous_last_pos};
    }

    const int concat_gap =
        std::abs(static_cast<int>(concat_match.size()) - static_cast<int>(text_b.size()));
    const int contiguous_gap =
        std::abs(static_cast<int>(contiguous_match.size()) - static_cast<int>(text_b.size()));
    const int length_tolerance =
        std::max(params_.merge.length_tolerance_min,
                 static_cast<int>(text_b.size()) / params_.merge.length_tolerance_divisor);
    const bool prefer_contiguous =
        contiguous_score >= concat_score - params_.merge.contiguous_slack &&
        contiguous_gap <= concat_gap + length_tolerance;

    if (prefer_contiguous || contiguous_score > concat_score + params_.merge.contiguous_override) {
        return {contiguous_match, contiguous_score, contiguous_last_pos};
    }
    return {concat_match, concat_score, concat_end};
}

ChunkDebug TextMatcher::build_single_debug(int text_b_length, const WindowPlan& plan,
                                           int coarse_candidates, int evaluated_windows,
                                           int candidate_lengths) const {
    return ChunkDebug{text_b_length,      plan.core_min_length,    plan.core_mid_length,
                      plan.core_max_length, plan.opened_min_length, plan.opened_mid_length,
                      plan.opened_max_length, plan.coarse_stride,   coarse_candidates,
                      candidate_lengths,  evaluated_windows};
}

void TextMatcher::store_last_debug(const std::vector<ChunkDebug>& chunk_debugs) {
    if (chunk_debugs.empty()) {
        last_match_debug_.reset();
        return;
    }
    WindowDebug debug{};
    debug.chunk_count = static_cast<int>(chunk_debugs.size());
    debug.core_min = chunk_debugs.front().core_min;
    debug.core_max = chunk_debugs.front().core_max;
    debug.opened_min = chunk_debugs.front().opened_min;
    debug.opened_max = chunk_debugs.front().opened_max;
    debug.coarse_candidates = 0;
    debug.evaluated_windows = 0;
    for (const auto& item : chunk_debugs) {
        debug.core_min = std::min(debug.core_min, item.core_min);
        debug.core_max = std::max(debug.core_max, item.core_max);
        debug.opened_min = std::min(debug.opened_min, item.opened_min);
        debug.opened_max = std::max(debug.opened_max, item.opened_max);
        debug.coarse_candidates += item.coarse_candidates;
        debug.evaluated_windows += item.evaluated_windows;
    }
    debug.chunk_debugs = chunk_debugs;
    last_match_debug_ = std::move(debug);
}

std::string TextMatcher::get_last_window_report() const {
    if (!last_match_debug_) {
        return "";
    }
    const WindowDebug& debug = *last_match_debug_;
    char chunk_part[32] = "";
    if (debug.chunk_count > 1) {
        std::snprintf(chunk_part, sizeof(chunk_part), ", chunks: %d", debug.chunk_count);
    }
    char report[256];
    std::snprintf(report, sizeof(report),
                  "Window length before expansion: %d~%d, after expansion: %d~%d%s, "
                  "coarse candidates: %d, refined windows: %d",
                  debug.core_min, debug.core_max, debug.opened_min, debug.opened_max, chunk_part,
                  debug.coarse_candidates, debug.evaluated_windows);
    return report;
}

void TextMatcher::advance_search_position(int search_start_pos, int best_core_end,
                                          int best_position) {
    // The winning window core can reach past the text that actually matched;
    // the end of the recovered span caps the advance.
    if (best_position < 0) {
        last_search_end_pos = std::max(search_start_pos, best_core_end);
        return;
    }
    int limit = best_position + 1;
    if (best_core_end >= 0) {
        limit = std::min(limit, best_core_end);
    }
    last_search_end_pos = std::max(search_start_pos, limit);
}

std::pair<std::u32string, int> TextMatcher::finalize_best(const std::u32string& text_b,
                                                          int search_start_pos,
                                                          WindowSearch& state) {
    if (state.opened_start >= 0 && state.opened_end > state.opened_start) {
        const auto [match, start, end] =
            recover_missing_edges(text_b, state.opened_start, state.opened_end);
        state.match = match;
        state.opened_end = end;
        state.position = end - 1;
    }
    advance_search_position(search_start_pos, state.core_end, state.position);
    return {state.match, state.position};
}

std::pair<MatchResult, std::optional<ChunkDebug>> TextMatcher::find_best_match_single(
    const std::u32string& text_b, bool start_from_last_pos, std::optional<double> timeout_limit) {
    const Clock::time_point start_time = Clock::now();
    const double limit = timeout_limit.value_or(time_threshold_);

    if (limit <= 0) {
        return {MatchResult::miss(0.0), std::nullopt};
    }
    if (text_b.empty() || text_a_.empty()) {
        return {MatchResult::miss(elapsed_seconds(start_time)), std::nullopt};
    }

    const int text_b_length = static_cast<int>(text_b.size());
    const WindowPlan plan = build_window_plan(text_b_length);
    const std::vector<int> candidate_lengths = build_length_candidates(plan);

    const int search_start_pos = start_from_last_pos ? last_search_end_pos : 0;

    // Exact substring: find returns the earliest occurrence, the same tie-break
    // the two-stage sweep emulates with its position-sorted heap.
    if (plan.core_min_length <= text_b_length && text_b_length <= plan.core_max_length) {
        const std::size_t found = text_a_.find(text_b, search_start_pos);
        if (found != std::u32string::npos) {
            const auto [opened_start, opened_end, core_end] =
                window_bounds(static_cast<int>(found), text_b_length, plan.extra_length);
            const auto [match, rec_start, rec_end] =
                recover_missing_edges(text_b, opened_start, opened_end);
            const int position = rec_end - 1;
            advance_search_position(search_start_pos, core_end, position);
            const ChunkDebug debug = build_single_debug(text_b_length, plan, 1, 1, 1);
            return {MatchResult{match, score_full_match_candidate(text_b, match), position,
                                elapsed_seconds(start_time)},
                    debug};
        }
    }

    const auto [coarse_starts, coarse_timed_out] =
        collect_coarse_starts(text_b, search_start_pos, plan, start_time, limit);

    WindowSearch state;
    bool timed_out = coarse_timed_out;
    if (!coarse_starts.empty() && !timed_out) {
        const auto refined = refine_candidates(text_b, search_start_pos, plan, candidate_lengths,
                                               coarse_starts, start_time, limit);
        state = refined.first;
        timed_out = refined.second;
    }

    const double search_time = elapsed_seconds(start_time);
    const ChunkDebug debug_info =
        build_single_debug(text_b_length, plan, static_cast<int>(coarse_starts.size()),
                           state.evaluated_windows, static_cast<int>(candidate_lengths.size()));
    if (timed_out || coarse_starts.empty() || state.similarity == 0.0) {
        return {MatchResult::miss(search_time), debug_info};
    }

    finalize_best(text_b, search_start_pos, state);
    // Score the text that will actually be shown (and copied), not the window
    // with its context, so an exact hit can clear a high threshold.
    const double similarity =
        std::max(state.similarity, score_full_match_candidate(text_b, state.match));
    return {MatchResult{state.match, similarity, state.position, search_time}, debug_info};
}

std::pair<TextMatcher::WindowSearch, bool> TextMatcher::refine_candidates(
    const std::u32string& text_b, int search_start_pos, const WindowPlan& plan,
    const std::vector<int>& candidate_lengths, const std::vector<int>& coarse_starts,
    Clock::time_point start_time, double timeout_limit) const {
    const int text_a_length = static_cast<int>(text_a_.size());
    const int refine_step = std::max(1, plan.coarse_stride / params_.refine.step_divisor);
    const int per_start_limit = std::max(1, params_.refine.starts_per_coarse);
    const int total_limit = std::max({static_cast<int>(coarse_starts.size()),
                                      params_.refine.min_starts,
                                      static_cast<int>(coarse_starts.size()) *
                                          params_.refine.starts_per_coarse});
    std::set<int> refined_starts;
    WindowSearch state;

    for (int coarse_start : coarse_starts) {
        const int refine_start = std::max(search_start_pos, coarse_start - plan.refine_radius);
        const int refine_end = std::min(text_a_length - 1, coarse_start + plan.refine_radius);
        int refined_here = 0;
        for (int window_start = refine_start; window_start <= refine_end;
             window_start += refine_step) {
            if (refined_here >= per_start_limit ||
                static_cast<int>(refined_starts.size()) >= total_limit) {
                break;
            }
            if (refined_starts.count(window_start)) {
                continue;
            }
            if (text_a_length - window_start < plan.core_min_length) {
                continue;
            }
            if (is_timeout(start_time, timeout_limit)) {
                return {state, true};
            }
            refined_starts.insert(window_start);
            ++refined_here;
            const auto [perfect, timed_out] = score_window_at_start(
                text_b, window_start, plan, candidate_lengths, state, start_time, timeout_limit);
            if (timed_out) {
                return {state, true};
            }
            if (perfect) {
                return {state, false};
            }
        }
    }
    return {state, false};
}

std::pair<bool, bool> TextMatcher::score_window_at_start(
    const std::u32string& text_b, int window_start, const WindowPlan& plan,
    const std::vector<int>& candidate_lengths, WindowSearch& state, Clock::time_point start_time,
    double timeout_limit) const {
    const int text_a_length = static_cast<int>(text_a_.size());
    for (int window_length : candidate_lengths) {
        if (is_timeout(start_time, timeout_limit)) {
            return {false, true};
        }
        if (text_a_length - window_start < window_length) {
            continue;
        }
        const auto [opened_start, opened_end, core_end] =
            window_bounds(window_start, window_length, plan.extra_length);
        const std::u32string current_window =
            text_a_.substr(opened_start, opened_end - opened_start);
        const int current_last_char_index = opened_end - 1;
        const double similarity = calculate_similarity(text_b, current_window, state.similarity);
        ++state.evaluated_windows;
        if (similarity > state.similarity) {
            state.similarity = similarity;
            state.match = current_window;
            state.position = current_last_char_index;
            state.opened_start = opened_start;
            state.opened_end = opened_end;
            state.core_end = core_end;
        }
        if (similarity >= params_.scoring.perfect_similarity) {
            return {true, false};
        }
    }
    return {false, false};
}

TextMatcher::ChunkWalk TextMatcher::walk_chunks(const std::vector<std::u32string>& text_b_chunks,
                                                bool start_from_last_pos,
                                                Clock::time_point start_time) {
    ChunkWalk walk;
    for (std::size_t chunk_index = 0; chunk_index < text_b_chunks.size(); ++chunk_index) {
        const std::u32string& chunk_text = text_b_chunks[chunk_index];
        const double elapsed = elapsed_seconds(start_time);
        const double remaining_time = time_threshold_ - elapsed;
        if (remaining_time <= 0) {
            walk.aborted_at = elapsed;
            return walk;
        }
        if (chunk_index > 0) {
            // Back off slightly so a deep hit does not skip across sentences.
            const int backtrack =
                std::max(params_.chunk.backtrack_min,
                         static_cast<int>(chunk_text.size()) / params_.chunk.backtrack_divisor);
            last_search_end_pos = std::max(0, last_search_end_pos - backtrack);
        }
        const bool use_last_pos = chunk_index == 0 ? start_from_last_pos : true;
        const auto [chunk_result, debug_info] =
            find_best_match_single(chunk_text, use_last_pos, remaining_time);
        if (debug_info) {
            walk.debugs.push_back(*debug_info);
        }
        if (!chunk_result.found() || chunk_result.similarity <= 0.0) {
            walk.aborted_at = elapsed_seconds(start_time);
            return walk;
        }
        const int chunk_end_pos = chunk_result.end_index;
        walk.matched.push_back(chunk_result.text);
        walk.similarities.push_back(chunk_result.similarity);
        const int chunk_start_pos =
            std::max(0, chunk_end_pos - static_cast<int>(chunk_result.text.size()) + 1);
        walk.ranges.emplace_back(chunk_start_pos, chunk_end_pos + 1);
        walk.last_end_pos = chunk_end_pos;
    }
    return walk;
}

MatchResult TextMatcher::find_best_match(const std::u32string& text_b, bool start_from_last_pos) {
    const Clock::time_point start_time = Clock::now();
    last_match_debug_.reset();
    if (text_b.empty() || text_a_.empty()) {
        return MatchResult::miss(elapsed_seconds(start_time));
    }

    if (static_cast<int>(text_b.size()) <= chunk_size_) {
        const auto [result, debug_info] =
            find_best_match_single(text_b, start_from_last_pos, time_threshold_);
        if (debug_info) {
            store_last_debug({*debug_info});
        }
        return result;
    }

    std::vector<std::u32string> text_b_chunks;
    for (std::size_t i = 0; i < text_b.size(); i += static_cast<std::size_t>(chunk_size_)) {
        text_b_chunks.push_back(text_b.substr(i, static_cast<std::size_t>(chunk_size_)));
    }
    ChunkWalk walk = walk_chunks(text_b_chunks, start_from_last_pos, start_time);
    if (walk.aborted_at) {
        store_last_debug(walk.debugs);
        return MatchResult::miss(*walk.aborted_at);
    }

    const auto [merged_match, merged_similarity, merged_end_pos] =
        merge_chunk_matches(text_b, walk.matched, walk.ranges);
    double sum = 0.0;
    for (double value : walk.similarities) {
        sum += value;
    }
    const double final_similarity =
        std::max(sum / static_cast<double>(walk.similarities.size()), merged_similarity);
    const int final_end_pos = merged_end_pos >= 0 ? merged_end_pos : walk.last_end_pos;

    store_last_debug(walk.debugs);
    return MatchResult{merged_match, final_similarity, final_end_pos, elapsed_seconds(start_time)};
}

MatchOutcome run_match(const std::u32string& text_a, const std::u32string& text_b,
                       double similarity_threshold, double time_threshold, int chunk_size,
                       double window_width_scale, const text::Tokenizer* tokenizer) {
    TextMatcher matcher(text_a, similarity_threshold, time_threshold, chunk_size,
                        window_width_scale, tokenizer);
    const MatchResult result = matcher.find_best_match(text_b);
    std::u32string match = result.text;
    const auto first_non_space = match.find_first_not_of(U' ');
    match = first_non_space == std::u32string::npos ? U"" : match.substr(first_non_space);
    return MatchOutcome{text_b, match, result.similarity, result.elapsed,
                        matcher.get_last_window_report(), result.found()};
}

}  // namespace matcher