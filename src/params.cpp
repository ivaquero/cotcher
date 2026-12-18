#include "params.hpp"

#include <algorithm>
#include <optional>
#include <sstream>
#include <stdexcept>
#include <type_traits>

#include "config.hpp"
#include "logging.hpp"
#include "paths.hpp"
#include "text.hpp"

namespace params {
namespace {

const char* LOGGER = "cotcher.params";

std::string node_repr(const toml::node& node) {
    std::ostringstream stream;
    stream << toml::node_view<const toml::node>{node};
    return stream.str();
}

// Parse a TOML file; log failures and honour "required".
bool parse_file(const std::filesystem::path& path, const char* label, bool required,
                toml::table& out) {
    try {
        out = toml::parse_file(path.string());
        return true;
    } catch (const toml::parse_error& error) {
        bootstrap_logging();
        logging::logf(LOGGER, logging::Level::Error, "Failed to read %s file %s: %s", label,
                      path.string().c_str(), std::string(error.description()).c_str());
        if (required) {
            throw std::runtime_error("Required matcher defaults file " + path.string() +
                                     " is unreadable");
        }
        return false;
    }
}

bool is_single_char_string(const toml::node& node) {
    const auto* str = node.as_string();
    if (!str) {
        return false;
    }
    std::u32string decoded;
    return text::utf8_decode(str->get(), decoded) && decoded.size() == 1;
}

bool is_compatible(const toml::node& base, const toml::node& value) {
    if (base.is_boolean()) {
        return value.is_boolean();
    }
    if (base.is_integer()) {
        return value.is_integer();
    }
    if (base.is_floating_point()) {
        return value.is_integer() || value.is_floating_point();
    }
    if (base.is_string()) {
        return value.is_string();
    }
    if (base.is_array()) {
        const auto* array = value.as_array();
        if (!array || array->empty()) {
            return false;
        }
        for (const auto& element : *array) {
            if (!is_single_char_string(element)) {
                return false;
            }
        }
        return true;
    }
    return false;
}

std::optional<double> minimum_for(const std::string& path) {
    const auto dot = path.rfind('.');
    const std::string key = dot == std::string::npos ? path : path.substr(dot + 1);
    static const std::vector<std::string> positive = {
        "stride_divisor",      "step_divisor",         "length_step_divisor",
        "backtrack_divisor",   "length_tolerance_divisor", "span_multiplier",
        "candidates_per_core", "percent_scale",        "max_candidates",
        "min_candidates",
    };
    static const std::vector<std::string> non_negative = {
        "extension_sides",        "starts_per_coarse",   "extension_ratio",
        "extension_min",       "min_radius",
        "radius_factor",          "min_starts",          "edge_scan_max",
        "punct_scan_max",         "min_expand",          "expand_ratio",
        "score_tolerance",        "gate_best_slack",     "gate_threshold_slack",
        "gate_absolute_min",      "min_ratio_floor",     "min_ratio_span",
        "min_scale",              "base_min_ratio",      "base_max_ratio",
        "backtrack_min",          "length_tolerance_min", "contiguous_slack",
        "contiguous_override",    "ratio",               "weighted",
        "partial",
    };
    if (std::find(positive.begin(), positive.end(), key) != positive.end()) {
        return 1.0;
    }
    if (std::find(non_negative.begin(), non_negative.end(), key) != non_negative.end()) {
        return 0.0;
    }
    return std::nullopt;
}

double numeric_value(const toml::node& node) {
    if (node.is_integer()) {
        return static_cast<double>(node.ref<int64_t>());
    }
    return node.ref<double>();
}

// toml::node is abstract; copy through visit into the concrete type.
void insert_copy(toml::table& dest, const std::string& key, const toml::node& src) {
    src.visit([&](const auto& element) {
        using T = std::decay_t<decltype(element)>;
        dest.insert(key, T{element});
    });
}

void merge_value(toml::table& merged, const std::string& key, const toml::node& base,
                 const toml::node& override, const std::string& path);

toml::table merge_table(const toml::table& base, const toml::node* override,
                        const std::string& path) {
    const toml::table* sub = override ? override->as_table() : nullptr;
    if (override && !sub) {
        logging::logf(LOGGER, logging::Level::Warning,
                      "Params %s is not a table: %s; using defaults",
                      path.empty() ? "<root>" : path.c_str(), node_repr(*override).c_str());
    }
    if (sub) {
        for (const auto& [key, value] : *sub) {
            if (!base.contains(key)) {
                const std::string child = path.empty() ? std::string(key) : path + "." + std::string(key);
                logging::logf(LOGGER, logging::Level::Warning,
                              "Params %s has unknown key '%s'; ignored", child.c_str(),
                              std::string(key).c_str());
            }
        }
    }
    toml::table merged;
    for (const auto& [key, sub_default] : base) {
        const std::string child = path.empty() ? std::string(key) : path + "." + std::string(key);
        const toml::node* sub_override = nullptr;
        if (sub) {
            sub_override = sub->get(key);
        }
        if (sub_override) {
            merge_value(merged, std::string(key), sub_default, *sub_override, child);
        } else {
            insert_copy(merged, std::string(key), sub_default);
        }
    }
    return merged;
}

void merge_value(toml::table& merged, const std::string& key, const toml::node& base,
                 const toml::node& override, const std::string& path) {
    if (base.is_table()) {
        merged.insert(key, merge_table(base.ref<toml::table>(), &override, path));
        return;
    }
    if (!is_compatible(base, override)) {
        logging::logf(LOGGER, logging::Level::Warning,
                      "Params %s has unexpected value: %s; using %s", path.c_str(),
                      node_repr(override).c_str(), node_repr(base).c_str());
        insert_copy(merged, key, base);
        return;
    }
    const auto minimum = minimum_for(path);
    if (minimum && override.is_number() && numeric_value(override) < *minimum) {
        logging::logf(LOGGER, logging::Level::Warning,
                      "Params %s = %s is below the minimum %g; using %g", path.c_str(),
                      node_repr(override).c_str(), *minimum, *minimum);
        if (base.is_integer()) {
            merged.insert(key, static_cast<int64_t>(*minimum));
        } else {
            merged.insert(key, *minimum);
        }
        return;
    }
    if (base.is_floating_point() && override.is_integer()) {
        merged.insert(key, static_cast<double>(override.ref<int64_t>()));
        return;
    }
    insert_copy(merged, key, override);
}

double as_double(const toml::node_view<const toml::node>& view) {
    if (view.is_integer()) {
        return static_cast<double>(*view.value<int64_t>());
    }
    return *view.value<double>();
}

int as_int(const toml::node_view<const toml::node>& view) {
    return static_cast<int>(*view.value<int64_t>());
}

ScoringWeights as_weights(const toml::node_view<const toml::node>& view) {
    return {as_double(view["ratio"]), as_double(view["weighted"]), as_double(view["partial"])};
}

std::u32string as_u32(const toml::node_view<const toml::node>& view) {
    return text::utf8_decode_lossy(*view.value<std::string>());
}

}  // namespace

std::filesystem::path default_params_file() {
    return paths::resolve_asset_path(std::string(CONFIG_DIR_NAME) + "/" + DEFAULTS_FILENAME);
}

toml::table load_default_params(const std::filesystem::path& path) {
    toml::table table;
    parse_file(path, "defaults", true, table);
    return table;
}

const toml::table& default_params() {
    static const toml::table table = load_default_params(default_params_file());
    return table;
}

std::filesystem::path params_file_path() {
    const auto exe = paths::executable_path();
    if (!exe.empty()) {
        const auto beside = exe.parent_path() / CONFIG_DIR_NAME / MATCHER_PARAMS_FILENAME;
        std::error_code ec;
        if (std::filesystem::is_regular_file(beside, ec)) {
            return beside;
        }
    }
    return paths::resolve_asset_path(std::string(CONFIG_DIR_NAME) + "/" + MATCHER_PARAMS_FILENAME);
}

toml::table read_source(const std::filesystem::path& path) {
    std::error_code ec;
    if (!std::filesystem::is_regular_file(path, ec)) {
        bootstrap_logging();
        logging::logf(LOGGER, logging::Level::Warning,
                      "Override file not found at %s, using baseline defaults",
                      path.string().c_str());
        return {};
    }
    toml::table table;
    parse_file(path, "override", false, table);
    return table;
}

toml::table merge_params(const toml::table& base, const toml::table& override) {
    return merge_table(base, &override, "");
}

toml::table load_matcher_params() {
    return merge_params(default_params(), read_source(params_file_path()));
}

MatcherParams MatcherParams::from_table(const toml::table& merged) {
    MatcherParams p{};
    const auto w = merged["window"];
    p.window = {as_double(w["base_min_ratio"]), as_double(w["base_max_ratio"]),
                as_double(w["min_ratio_floor"]), as_double(w["min_ratio_span"]),
                as_double(w["min_scale"])};
    const auto c = merged["context"];
    p.context = {as_double(c["extension_ratio"]), as_int(c["extension_min"]),
                 as_int(c["extension_sides"])};
    const auto co = merged["coarse"];
    p.coarse = {as_int(co["stride_divisor"]), as_int(co["max_candidates"]),
                as_int(co["min_candidates"]), as_int(co["span_multiplier"]),
                as_int(co["candidates_per_core"])};
    const auto r = merged["refine"];
    p.refine = {as_int(r["min_radius"]),
                as_int(r["radius_factor"]),
                as_int(r["step_divisor"]),
                as_int(r["length_step_divisor"]),
                as_int(r["exact_length_enumeration_span"]),
                as_int(r["min_starts"]),
                as_int(r["starts_per_coarse"]),
                as_double(r["gate_best_slack"]),
                as_double(r["gate_threshold_slack"]),
                as_double(r["gate_absolute_min"]),
                as_weights(r["weights"])};
    const auto s = merged["scoring"];
    p.scoring = {as_double(s["percent_scale"]), as_double(s["perfect_similarity"])};
    const auto rec = merged["recovery"];
    p.recovery = {as_int(rec["edge_scan_max"]),
                  as_int(rec["punct_scan_max"]),
                  as_u32(rec["trailing_punctuation"]),
                  {},
                  as_int(rec["min_expand"]),
                  as_double(rec["expand_ratio"]),
                  as_double(rec["score_tolerance"])};
    if (const auto* array = rec["apostrophe_chars"].as_array()) {
        for (const auto& element : *array) {
            p.recovery.apostrophe_chars += text::utf8_decode_lossy(element.ref<std::string>());
        }
    }
    const auto ch = merged["chunk"];
    p.chunk = {as_int(ch["backtrack_min"]), as_int(ch["backtrack_divisor"])};
    const auto m = merged["merge"];
    p.merge = {as_int(m["length_tolerance_min"]), as_int(m["length_tolerance_divisor"]),
               as_double(m["contiguous_slack"]), as_double(m["contiguous_override"]),
               as_weights(m["weights"])};
    return p;
}

const MatcherParams& matcher_params() {
    static const MatcherParams instance = MatcherParams::from_table(load_matcher_params());
    return instance;
}

void bootstrap_logging() {
    if (logging::stderr_available() || logging::has_sinks()) {
        return;
    }
    try {
        config::configure_logging();
    } catch (...) {
        // Never add a second exception on top of the underlying load failure.
    }
}

}  // namespace params