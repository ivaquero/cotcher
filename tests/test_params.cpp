#include <catch2/catch_test_macros.hpp>

#include <filesystem>
#include <fstream>
#include <sstream>
#include <string>
#include <vector>

#include <toml++/toml.hpp>

#include "config.hpp"
#include "logging.hpp"
#include "params.hpp"
#include "paths.hpp"
#include "test_util.hpp"

namespace {

namespace fs = std::filesystem;

const char* BAD_TOML = "[window\nbase_min_ratio = ";

toml::table patched(const std::vector<std::pair<std::string, toml::table>>& sections) {
    toml::table merged = params::default_params();
    for (const auto& [name, patch] : sections) {
        toml::table section = *merged[name].as_table();
        for (const auto& [key, value] : patch) {
            section.insert_or_assign(key, value);
        }
        merged.insert_or_assign(name, std::move(section));
    }
    return merged;
}

std::pair<toml::table, std::vector<std::string>> merge_with(const toml::table& override) {
    test_util::LogCapture capture;
    auto merged = params::merge_params(params::default_params(), override);
    return {std::move(merged), capture.messages};
}

bool any_contains(const std::vector<std::string>& messages, const std::string& needle) {
    for (const auto& message : messages) {
        if (message.find(needle) != std::string::npos) {
            return true;
        }
    }
    return false;
}

struct PathFixture {
    test_util::TempDir tmp;
    fs::path root;
    PathFixture() : root(tmp.path()) {
        tmp.write("cotcher.exe", "");
        paths::set_executable_path_for_testing(root / "cotcher.exe");
        paths::set_asset_base_dir_for_testing(root / "_MEI00000");
    }
    ~PathFixture() {
        paths::set_executable_path_for_testing({});
        paths::set_asset_base_dir_for_testing({});
    }
};

}  // namespace

TEST_CASE("the default tree carries every key the matcher reads", "[params]") {
    const std::vector<std::pair<std::string, std::string>> required = {
        {"window", "base_min_ratio"},
        {"window", "base_max_ratio"},
        {"window", "min_ratio_floor"},
        {"window", "min_ratio_span"},
        {"window", "min_scale"},
        {"context", "extension_ratio"},
        {"context", "extension_min"},
        {"context", "extension_sides"},
        {"coarse", "stride_divisor"},
        {"coarse", "max_candidates"},
        {"coarse", "min_candidates"},
        {"coarse", "span_multiplier"},
        {"coarse", "candidates_per_core"},
        {"refine", "min_radius"},
        {"refine", "radius_factor"},
        {"refine", "step_divisor"},
        {"refine", "length_step_divisor"},
        {"refine", "exact_length_enumeration_span"},
        {"refine", "min_starts"},
        {"refine", "starts_per_coarse"},
        {"refine", "gate_best_slack"},
        {"refine", "gate_threshold_slack"},
        {"refine", "gate_absolute_min"},
        {"refine", "weights"},
        {"scoring", "percent_scale"},
        {"scoring", "perfect_similarity"},
        {"recovery", "edge_scan_max"},
        {"recovery", "punct_scan_max"},
        {"recovery", "trailing_punctuation"},
        {"recovery", "apostrophe_chars"},
        {"recovery", "min_expand"},
        {"recovery", "expand_ratio"},
        {"recovery", "score_tolerance"},
        {"chunk", "backtrack_min"},
        {"chunk", "backtrack_divisor"},
        {"merge", "length_tolerance_min"},
        {"merge", "length_tolerance_divisor"},
        {"merge", "contiguous_slack"},
        {"merge", "contiguous_override"},
        {"merge", "weights"},
    };
    const auto& defaults = params::default_params();
    for (const auto& [section, key] : required) {
        CAPTURE(section, key);
        REQUIRE(defaults.contains(section));
        REQUIRE(defaults[section].as_table()->contains(key));
    }
}

TEST_CASE("the defaults file is the source of default params", "[params]") {
    const auto loaded = params::load_default_params(params::default_params_file());
    REQUIRE(loaded == params::default_params());
}

TEST_CASE("the shipped override is empty or a valid subset", "[params]") {
    const auto path = params::params_file_path();
    REQUIRE(fs::is_regular_file(path));
    const auto override = toml::parse_file(path.string());
    const auto& base = params::default_params();

    struct Check {
        void operator()(const toml::table& sub, const toml::table& top,
                        const std::string& path) const {
            for (const auto& [key, value] : sub) {
                const std::string child = path.empty() ? std::string(key) : path + "." + std::string(key);
                CAPTURE(child);
                REQUIRE(top.contains(key));
                if (value.is_table()) {
                    REQUIRE(top[key].is_table());
                    (*this)(*value.as_table(), *top[key].as_table(), child);
                }
            }
        }
    };
    Check{}(override, base, "");
}

TEST_CASE("empty override returns the baseline", "[params]") {
    const auto [merged, messages] = merge_with(toml::table{});
    REQUIRE(merged == params::default_params());
    REQUIRE(messages.empty());
}

TEST_CASE("full override is accepted", "[params]") {
    const auto [merged, messages] =
        merge_with(patched({{"window", toml::table{{"base_min_ratio", 0.75}}}}));
    REQUIRE(merged["window"]["base_min_ratio"].value<double>() == 0.75);
    REQUIRE(messages.empty());
}

TEST_CASE("wrong type scalar falls back per key", "[params]") {
    const auto [merged, messages] =
        merge_with(patched({{"window", toml::table{{"base_min_ratio", "nope"}}}}));
    REQUIRE(merged["window"]["base_min_ratio"] ==
            params::default_params()["window"]["base_min_ratio"]);
    REQUIRE(any_contains(messages, "window.base_min_ratio"));
}

TEST_CASE("bool is rejected for int and float keys", "[params]") {
    const auto [merged, messages] = merge_with(patched({
        {"coarse", toml::table{{"stride_divisor", true}}},
        {"scoring", toml::table{{"percent_scale", false}}},
    }));
    REQUIRE(merged["coarse"]["stride_divisor"] ==
            params::default_params()["coarse"]["stride_divisor"]);
    REQUIRE(merged["scoring"]["percent_scale"] ==
            params::default_params()["scoring"]["percent_scale"]);
}

TEST_CASE("int is promoted to float for float keys", "[params]") {
    const auto [merged, messages] =
        merge_with(patched({{"scoring", toml::table{{"percent_scale", 200}}}}));
    REQUIRE(merged["scoring"]["percent_scale"].is_floating_point());
    REQUIRE(merged["scoring"]["percent_scale"].value<double>() == 200.0);
}

TEST_CASE("section shape mismatch uses the baseline", "[params]") {
    toml::table payload = params::default_params();
    payload.insert_or_assign("window", "not a table");
    const auto [merged, messages] = merge_with(payload);
    REQUIRE(merged["window"] == params::default_params()["window"]);
    REQUIRE(any_contains(messages, "window is not a table"));
}

TEST_CASE("empty apostrophe list is rejected", "[params]") {
    const auto [merged, messages] =
        merge_with(patched({{"recovery", toml::table{{"apostrophe_chars", toml::array{}}}}}));
    REQUIRE(merged["recovery"]["apostrophe_chars"] ==
            params::default_params()["recovery"]["apostrophe_chars"]);
}

TEST_CASE("multi-char apostrophe entry is rejected", "[params]") {
    const auto [merged, messages] = merge_with(patched(
        {{"recovery", toml::table{{"apostrophe_chars", toml::array{"ab", "'"}}}}}));
    REQUIRE(merged["recovery"]["apostrophe_chars"] ==
            params::default_params()["recovery"]["apostrophe_chars"]);
}

TEST_CASE("missing section leaves the baseline untouched", "[params]") {
    const auto [merged, messages] =
        merge_with(toml::table{{"window", toml::table{{"base_min_ratio", 0.70}}}});
    REQUIRE(merged["window"]["base_min_ratio"].value<double>() == 0.70);
    for (const char* other : {"context", "coarse", "refine", "scoring", "recovery", "chunk",
                              "merge"}) {
        CAPTURE(other);
        REQUIRE(merged[other] == params::default_params()[other]);
    }
}

TEST_CASE("weights override still produces all three fields", "[params]") {
    const auto [merged, messages] = merge_with(
        patched({{"refine", toml::table{{"weights", toml::table{{"ratio", 0.60}}}}}}));
    const auto& weights = merged["refine"]["weights"];
    REQUIRE(weights["ratio"].value<double>() == 0.60);
    REQUIRE(weights["weighted"] == params::default_params()["refine"]["weights"]["weighted"]);
    REQUIRE(weights["partial"] == params::default_params()["refine"]["weights"]["partial"]);
}

TEST_CASE("unknown override key is ignored not added", "[params]") {
    const auto [merged, messages] =
        merge_with(toml::table{{"window", toml::table{{"nonsense", 1}}}});
    REQUIRE(merged["window"] == params::default_params()["window"]);
    REQUIRE_FALSE(merged["window"].as_table()->contains("nonsense"));
}

TEST_CASE("zero divisor is raised to one", "[params]") {
    const auto [merged, messages] =
        merge_with(patched({{"coarse", toml::table{{"stride_divisor", 0}}}}));
    REQUIRE(merged["coarse"]["stride_divisor"].value<int64_t>() == 1);
    REQUIRE(any_contains(messages, "below the minimum"));
}

TEST_CASE("negative tunables are raised to zero", "[params]") {
    const auto [merged, messages] =
        merge_with(patched({{"context", toml::table{{"extension_sides", -2}}},
                            {"recovery", toml::table{{"edge_scan_max", -8}}}}));
    REQUIRE(merged["context"]["extension_sides"].value<int64_t>() == 0);
    REQUIRE(merged["recovery"]["edge_scan_max"].value<int64_t>() == 0);
    REQUIRE(any_contains(messages, "below the minimum"));
}

TEST_CASE("zero percent scale is raised to one", "[params]") {
    const auto [merged, messages] =
        merge_with(patched({{"scoring", toml::table{{"percent_scale", 0}}}}));
    REQUIRE(merged["scoring"]["percent_scale"].is_floating_point());
    REQUIRE(merged["scoring"]["percent_scale"].value<double>() == 1.0);
    REQUIRE(any_contains(messages, "below the minimum"));
}

TEST_CASE("unknown override key is reported", "[params]") {
    const auto [merged, messages] =
        merge_with(toml::table{{"window", toml::table{{"base_mix_ratio", 0.8}}}});
    REQUIRE(merged["window"] == params::default_params()["window"]);
    REQUIRE(any_contains(messages, "unknown key"));
}

TEST_CASE("missing override file returns an empty table", "[params]") {
    test_util::TempDir tmp;
    test_util::LogCapture capture;
    REQUIRE(params::read_source(tmp.path() / params::MATCHER_PARAMS_FILENAME).empty());
    REQUIRE(capture.any_contains("not found"));
}

TEST_CASE("malformed override file returns an empty table", "[params]") {
    test_util::TempDir tmp;
    const auto path = tmp.write(params::MATCHER_PARAMS_FILENAME, BAD_TOML);
    test_util::LogCapture capture;
    REQUIRE(params::read_source(path).empty());
    REQUIRE(capture.any_contains("Failed to read"));
}

TEST_CASE("a valid defaults file returns the parsed table", "[params]") {
    test_util::TempDir tmp;
    const auto path = tmp.write(params::DEFAULTS_FILENAME, "[window]\nbase_min_ratio = 0.9\n");
    const auto loaded = params::load_default_params(path);
    REQUIRE(loaded == toml::table{{"window", toml::table{{"base_min_ratio", 0.9}}}});
}

TEST_CASE("a missing defaults file raises", "[params]") {
    test_util::TempDir tmp;
    test_util::LogCapture capture;
    REQUIRE_THROWS_AS(params::load_default_params(tmp.path() / "absent.toml"),
                      std::runtime_error);
}

TEST_CASE("malformed defaults toml raises", "[params]") {
    test_util::TempDir tmp;
    const auto path = tmp.write(params::DEFAULTS_FILENAME, BAD_TOML);
    test_util::LogCapture capture;
    REQUIRE_THROWS_AS(params::load_default_params(path), std::runtime_error);
}

TEST_CASE("params path prefers the copy beside the executable", "[params]") {
    PathFixture fixture;
    const auto beside = fixture.tmp.write(
        std::string(params::CONFIG_DIR_NAME) + "/" + params::MATCHER_PARAMS_FILENAME, "");
    REQUIRE(params::params_file_path() == beside);
}

TEST_CASE("params path falls back to the bundled copy", "[params]") {
    PathFixture fixture;
    const auto bundled = fixture.root / "_MEI00000" / params::CONFIG_DIR_NAME /
                         params::MATCHER_PARAMS_FILENAME;
    REQUIRE(params::params_file_path() == bundled);
}

TEST_CASE("bootstrap short-circuits when stderr exists", "[params]") {
    logging::clear_sinks();
    logging::set_stderr_available_for_testing(true);
    params::bootstrap_logging();
    REQUIRE_FALSE(logging::has_sinks());
}

TEST_CASE("bootstrap installs a sink when stderr is missing", "[params]") {
    test_util::TempDir tmp;
    logging::clear_sinks();
    logging::set_stderr_available_for_testing(false);
    config::set_log_file_path_for_testing(tmp.path() / "cotcher.log");
    params::bootstrap_logging();
    REQUIRE(logging::has_sinks());
    logging::clear_sinks();
    logging::set_stderr_available_for_testing(true);
    config::set_log_file_path_for_testing({});
}

TEST_CASE("bootstrap is idempotent when a sink is present", "[params]") {
    test_util::TempDir tmp;
    logging::clear_sinks();
    config::set_log_file_path_for_testing(tmp.path() / "cotcher.log");
    config::configure_logging();
    logging::set_stderr_available_for_testing(false);
    params::bootstrap_logging();
    logging::log("cotcher.params", logging::Level::Warning, "probe message");
    std::ifstream stream(tmp.path() / "cotcher.log");
    std::ostringstream buffer;
    buffer << stream.rdbuf();
    const std::string text = buffer.str();
    std::size_t count = 0;
    for (std::size_t pos = text.find("probe message"); pos != std::string::npos;
         pos = text.find("probe message", pos + 1)) {
        ++count;
    }
    REQUIRE(count == 1);
    logging::clear_sinks();
    logging::set_stderr_available_for_testing(true);
    config::set_log_file_path_for_testing({});
}

TEST_CASE("bootstrap never raises on top of a load failure", "[params]") {
    test_util::TempDir tmp;
    const auto blocker = tmp.write("not-a-directory", "");
    logging::clear_sinks();
    logging::set_stderr_available_for_testing(false);
    config::set_log_file_path_for_testing(blocker / "cotcher.log");
    params::bootstrap_logging();
    REQUIRE(logging::has_sinks());
    logging::clear_sinks();
    logging::set_stderr_available_for_testing(true);
    config::set_log_file_path_for_testing({});
}

TEST_CASE("failure paths trigger the bootstrap", "[params]") {
    test_util::TempDir tmp;
    const auto bad = tmp.write(params::DEFAULTS_FILENAME, BAD_TOML);
    logging::clear_sinks();
    logging::set_stderr_available_for_testing(false);
    config::set_log_file_path_for_testing(tmp.path() / "cotcher.log");
    REQUIRE_THROWS_AS(params::load_default_params(bad), std::runtime_error);
    REQUIRE(logging::has_sinks());
    logging::clear_sinks();

    const auto bad_override = tmp.write(params::MATCHER_PARAMS_FILENAME, BAD_TOML);
    REQUIRE(params::read_source(bad_override).empty());
    REQUIRE(logging::has_sinks());
    logging::clear_sinks();
    logging::set_stderr_available_for_testing(true);
    config::set_log_file_path_for_testing({});
}

TEST_CASE("the typed params line up with the baseline toml", "[params]") {
    const auto& p = params::matcher_params();
    const auto& defaults = params::default_params();
    REQUIRE(p.window.base_min_ratio == defaults["window"]["base_min_ratio"].value<double>());
    REQUIRE(p.window.base_max_ratio == defaults["window"]["base_max_ratio"].value<double>());
    REQUIRE(p.window.min_scale == defaults["window"]["min_scale"].value<double>());
    REQUIRE(p.scoring.percent_scale == defaults["scoring"]["percent_scale"].value<double>());
    REQUIRE(p.scoring.perfect_similarity ==
            defaults["scoring"]["perfect_similarity"].value<double>());
}