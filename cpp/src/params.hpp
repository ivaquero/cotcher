#pragma once

#include <filesystem>
#include <string>

#include <toml++/toml.hpp>

namespace params {

inline constexpr const char* CONFIG_DIR_NAME = "config";
inline constexpr const char* DEFAULTS_FILENAME = "defaults.toml";
inline constexpr const char* MATCHER_PARAMS_FILENAME = "matcher_params.toml";

struct ScoringWeights {
    double ratio = 0.0;
    double weighted = 0.0;
    double partial = 0.0;

    bool operator==(const ScoringWeights&) const = default;
};

// Typed view of the merged TOML tree; every knob the matcher reads.
struct MatcherParams {
    struct Window {
        double base_min_ratio;
        double base_max_ratio;
        double min_ratio_floor;
        double min_ratio_span;
        double min_scale;
    } window;
    struct Context {
        double extension_ratio;
        int extension_min;
        int extension_sides;
    } context;
    struct Coarse {
        int stride_divisor;
        int max_candidates;
        int min_candidates;
        int span_multiplier;
        int candidates_per_core;
    } coarse;
    struct Refine {
        int min_radius;
        int radius_factor;
        int step_divisor;
        int length_step_divisor;
        int exact_length_enumeration_span;
        int min_starts;
        int starts_per_coarse;
        double gate_best_slack;
        double gate_threshold_slack;
        double gate_absolute_min;
        ScoringWeights weights;
    } refine;
    struct Scoring {
        double percent_scale;
        double perfect_similarity;
    } scoring;
    struct Recovery {
        int edge_scan_max;
        int punct_scan_max;
        std::u32string trailing_punctuation;
        std::u32string apostrophe_chars;
        int min_expand;
        double expand_ratio;
        double score_tolerance;
    } recovery;
    struct Chunk {
        int backtrack_min;
        int backtrack_divisor;
    } chunk;
    struct Merge {
        int length_tolerance_min;
        int length_tolerance_divisor;
        double contiguous_slack;
        double contiguous_override;
        ScoringWeights weights;
    } merge;

    static MatcherParams from_table(const toml::table& merged);
};

std::filesystem::path default_params_file();

// The baseline is mandatory: an unreadable defaults.toml throws std::runtime_error.
toml::table load_default_params(const std::filesystem::path& path);
const toml::table& default_params();

// The override copy beside the executable wins; otherwise the asset-tree copy.
std::filesystem::path params_file_path();

// Every failure degrades to an empty table.
toml::table read_source(const std::filesystem::path& path);

// Recursively overlay the override onto the baseline, logging every rejection.
toml::table merge_params(const toml::table& base, const toml::table& override);

toml::table load_matcher_params();
const MatcherParams& matcher_params();

// Installs the rotating log handler when there is no console to warn on.
void bootstrap_logging();

}  // namespace params