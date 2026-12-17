#include <catch2/catch_test_macros.hpp>

#include <filesystem>
#include <fstream>
#include <sstream>
#include <string>

#include "config.hpp"
#include "logging.hpp"
#include "paths.hpp"
#include "test_util.hpp"

namespace {

namespace fs = std::filesystem;

// A source run: no exe override, assets resolve from the repository root.
struct SourceRun {
    SourceRun() {
        paths::set_executable_path_for_testing({});
        paths::set_asset_base_dir_for_testing({});
        config::set_log_file_path_for_testing({});
    }
    ~SourceRun() {
        paths::set_executable_path_for_testing({});
        paths::set_asset_base_dir_for_testing({});
        config::set_log_file_path_for_testing({});
    }
};

// The C++ stand-in for PyInstaller's frozen layout: an executable with the
// asset tree beside it (config/defaults.toml marks the deployment).
struct FrozenRun {
    test_util::TempDir tmp;
    fs::path root;
    explicit FrozenRun(bool deployed = false) : root(tmp.path()) {
        fs::create_directories(root / "_MEI00000");
        tmp.write("cotcher.exe", "");
        if (deployed) {
            tmp.write("config/defaults.toml", "");
        }
        paths::set_executable_path_for_testing(root / "cotcher.exe");
        paths::set_asset_base_dir_for_testing(root / "_MEI00000");
    }
    ~FrozenRun() {
        paths::set_executable_path_for_testing({});
        paths::set_asset_base_dir_for_testing({});
        config::set_log_file_path_for_testing({});
        logging::clear_sinks();
    }
};

std::string read_file(const fs::path& path) {
    std::ifstream stream(path, std::ios::binary);
    std::ostringstream buffer;
    buffer << stream.rdbuf();
    return buffer.str();
}

int count_occurrences(const std::string& text, const std::string& needle) {
    int count = 0;
    for (std::size_t pos = text.find(needle); pos != std::string::npos;
         pos = text.find(needle, pos + needle.size())) {
        ++count;
    }
    return count;
}

}  // namespace

TEST_CASE("source run resolves the config next to the asset root", "[config]") {
    SourceRun run;
    const auto path = config::config_file_path();
    REQUIRE(path.parent_path() == paths::resolve_asset_path("config.toml").parent_path());
    REQUIRE(path.filename() == config::APP_CONFIG_FILENAME);
}

TEST_CASE("frozen prefers the copy beside the executable", "[config]") {
    FrozenRun run;
    const auto beside = run.tmp.write(config::APP_CONFIG_FILENAME, "[matcher]\n");
    REQUIRE(config::config_file_path() == beside);
}

TEST_CASE("frozen falls back to the bundled copy", "[config]") {
    FrozenRun run;
    REQUIRE(config::config_file_path() == run.root / "_MEI00000" / config::APP_CONFIG_FILENAME);
}

namespace {

struct LoadFixture {
    FrozenRun run;
    fs::path target;
    LoadFixture() : target(run.root / config::APP_CONFIG_FILENAME) {}

    std::pair<config::AppConfig, std::string> load(const std::string* text) {
        if (text == nullptr) {
            std::error_code ec;
            fs::remove(target, ec);
        } else {
            run.tmp.write(config::APP_CONFIG_FILENAME, *text);
        }
        test_util::LogCapture capture;
        const auto loaded = config::load_app_config();
        std::string log;
        for (const auto& message : capture.messages) {
            log += message + "\n";
        }
        return {loaded, log};
    }
};

}  // namespace

TEST_CASE("missing file falls back to defaults", "[config]") {
    LoadFixture fixture;
    const auto [loaded, log] = fixture.load(nullptr);
    REQUIRE(loaded == config::default_app_config());
    REQUIRE(log.find("Config file not found") != std::string::npos);
}

TEST_CASE("malformed toml falls back to defaults", "[config]") {
    LoadFixture fixture;
    const std::string text = "[matcher\nsimilarity_threshold = 0.8\n";
    const auto [loaded, log] = fixture.load(&text);
    REQUIRE(loaded == config::default_app_config());
    REQUIRE(log.find("Failed to read config file") != std::string::npos);
}

TEST_CASE("empty file keeps every default", "[config]") {
    LoadFixture fixture;
    const std::string text;
    REQUIRE(fixture.load(&text).first == config::default_app_config());
}

TEST_CASE("threshold above range is clamped", "[config]") {
    LoadFixture fixture;
    const std::string text = "[matcher]\nsimilarity_threshold = 80\n";
    const auto [loaded, log] = fixture.load(&text);
    REQUIRE(loaded.matcher.similarity_threshold == 1.0);
    REQUIRE(log.find("out of") != std::string::npos);
}

TEST_CASE("threshold below range is clamped", "[config]") {
    LoadFixture fixture;
    const std::string text = "[matcher]\nsimilarity_threshold = -1\n";
    const auto [loaded, log] = fixture.load(&text);
    REQUIRE(loaded.matcher.similarity_threshold == 0.01);
    REQUIRE(log.find("out of") != std::string::npos);
}

TEST_CASE("string threshold falls back to default", "[config]") {
    LoadFixture fixture;
    const std::string text = "[matcher]\nsimilarity_threshold = \"0.8\"\n";
    const auto [loaded, log] = fixture.load(&text);
    REQUIRE(loaded.matcher.similarity_threshold ==
            config::default_app_config().matcher.similarity_threshold);
    REQUIRE(log.find("unexpected type") != std::string::npos);
}

TEST_CASE("boolean is not accepted as a number", "[config]") {
    LoadFixture fixture;
    const std::string text = "[matcher]\nsimilarity_threshold = true\n";
    const auto [loaded, log] = fixture.load(&text);
    REQUIRE(loaded.matcher.similarity_threshold ==
            config::default_app_config().matcher.similarity_threshold);
    REQUIRE(log.find("unexpected type") != std::string::npos);
}

TEST_CASE("integer is not accepted as a boolean", "[config]") {
    LoadFixture fixture;
    const std::string text = "[ui]\nauto_paste_enabled = 1\n";
    const auto [loaded, log] = fixture.load(&text);
    REQUIRE(loaded.ui.auto_paste_enabled == config::default_app_config().ui.auto_paste_enabled);
    REQUIRE(log.find("unexpected type") != std::string::npos);
}

TEST_CASE("boolean flags are read when they are real booleans", "[config]") {
    LoadFixture fixture;
    const std::string text = "[ui]\nauto_paste_enabled = true\n";
    const auto [loaded, log] = fixture.load(&text);
    REQUIRE(loaded.ui.auto_paste_enabled);
    REQUIRE(log.empty());
}

TEST_CASE("minimum size never exceeds the window", "[config]") {
    LoadFixture fixture;
    const std::string text = "[window]\nwidth = 300\nmin_width = 900\n";
    const auto [loaded, log] = fixture.load(&text);
    REQUIRE(loaded.window.width == 300);
    REQUIRE(loaded.window.min_width == 300);
}

TEST_CASE("minimum height never exceeds the window", "[config]") {
    LoadFixture fixture;
    const std::string text = "[window]\nheight = 300\nmin_height = 900\n";
    const auto [loaded, log] = fixture.load(&text);
    REQUIRE(loaded.window.height == 300);
    REQUIRE(loaded.window.min_height == 300);
    REQUIRE(log.empty());
}

TEST_CASE("time threshold is clamped to its range", "[config]") {
    LoadFixture fixture;
    for (const auto& [raw, expected] : std::vector<std::pair<std::string, double>>{
             {"0", 1.0}, {"999", 60.0}}) {
        CAPTURE(raw);
        const std::string text = "[matcher]\ntime_threshold = " + raw + "\n";
        const auto [loaded, log] = fixture.load(&text);
        REQUIRE(loaded.matcher.time_threshold == expected);
        REQUIRE(log.find("out of") != std::string::npos);
    }
}

TEST_CASE("candidate window width percent is clamped to its range", "[config]") {
    LoadFixture fixture;
    for (const auto& [raw, expected] :
         std::vector<std::pair<std::string, int>>{{"10", 50}, {"500", 200}}) {
        CAPTURE(raw);
        const std::string text = "[matcher]\ncandidate_window_width_percent = " + raw + "\n";
        const auto [loaded, log] = fixture.load(&text);
        REQUIRE(loaded.matcher.candidate_window_width_percent == expected);
        REQUIRE(log.find("out of") != std::string::npos);
    }
}

TEST_CASE("right margin is clamped to its range", "[config]") {
    LoadFixture fixture;
    for (const auto& [raw, expected] :
         std::vector<std::pair<std::string, int>>{{"-5", 0}, {"9999", 500}}) {
        CAPTURE(raw);
        const std::string text = "[window]\nright_margin = " + raw + "\n";
        const auto [loaded, log] = fixture.load(&text);
        REQUIRE(loaded.window.right_margin == expected);
        REQUIRE(log.find("out of") != std::string::npos);
    }
}

TEST_CASE("window width and height are clamped to their range", "[config]") {
    LoadFixture fixture;
    const std::string text = "[window]\nwidth = 50\nheight = 99999\n";
    const auto [loaded, log] = fixture.load(&text);
    REQUIRE(loaded.window.width == 200);
    REQUIRE(loaded.window.height == 10000);
    REQUIRE(log.find("out of") != std::string::npos);
}

TEST_CASE("runtime intervals are clamped to their range", "[config]") {
    LoadFixture fixture;
    struct Row {
        std::string raw;
        std::string key;
        int expected;
    };
    for (const Row& row : std::vector<Row>{{"1", "clipboard_poll_interval", 50},
                                           {"0", "match_debounce", 1},
                                           {"99999", "match_debounce", 60000}}) {
        CAPTURE(row.key, row.raw);
        const std::string text = "[runtime]\n" + row.key + " = " + row.raw + "\n";
        const auto [loaded, log] = fixture.load(&text);
        const int actual = row.key == "clipboard_poll_interval"
                               ? loaded.runtime.clipboard_poll_interval
                               : loaded.runtime.match_debounce;
        REQUIRE(actual == row.expected);
        REQUIRE(log.find("out of") != std::string::npos);
    }
}

TEST_CASE("in-range values are kept verbatim", "[config]") {
    LoadFixture fixture;
    const std::string text =
        "[matcher]\nsimilarity_threshold = 0.5\ntime_threshold = 45\n"
        "[runtime]\nmatch_debounce = 250\n";
    const auto [loaded, log] = fixture.load(&text);
    REQUIRE(loaded.matcher.similarity_threshold == 0.5);
    REQUIRE(loaded.matcher.time_threshold == 45.0);
    REQUIRE(loaded.runtime.match_debounce == 250);
    REQUIRE(log.empty());
}

TEST_CASE("chunk size below range is clamped", "[config]") {
    LoadFixture fixture;
    const std::string text = "[matcher]\nchunk_size = 0\n";
    const auto [loaded, log] = fixture.load(&text);
    REQUIRE(loaded.matcher.chunk_size == 50);
    REQUIRE(log.find("out of") != std::string::npos);
}

TEST_CASE("unknown keys and tables are ignored", "[config]") {
    LoadFixture fixture;
    const std::string text = "[matcher]\nunknown_key = 1\n[unknown_table]\nx = 1\n";
    const auto [loaded, log] = fixture.load(&text);
    REQUIRE(loaded == config::default_app_config());
    REQUIRE(log.empty());
}

TEST_CASE("fractional ui values are rounded to the widget grid", "[config]") {
    LoadFixture fixture;
    const std::string text =
        "[matcher]\nsimilarity_threshold = 0.855\ntime_threshold = 1.5\n";
    const auto [loaded, log] = fixture.load(&text);
    REQUIRE(loaded.matcher.similarity_threshold == 0.85);
    REQUIRE(loaded.matcher.time_threshold == 2.0);
    REQUIRE(log.empty());
}

TEST_CASE("mistyped section is reported and ignored", "[config]") {
    LoadFixture fixture;
    const std::string text = "matcher = 3\n";
    const auto [loaded, log] = fixture.load(&text);
    REQUIRE(loaded == config::default_app_config());
    REQUIRE(log.find("is not a table") != std::string::npos);
}

TEST_CASE("log file sits beside the executable when deployed", "[config]") {
    FrozenRun run(true);
    REQUIRE(config::log_file_path() == run.root / config::LOG_FILENAME);
}

TEST_CASE("log file sits under logs for a source run", "[config]") {
    SourceRun run;
    const auto path = config::log_file_path();
    REQUIRE(path.parent_path() == paths::resolve_asset_path(config::LOG_SUBDIR));
    REQUIRE(path.filename() == config::LOG_FILENAME);
}

TEST_CASE("records are written to the log file", "[config]") {
    FrozenRun run(true);
    config::configure_logging();
    logging::log(config::LOGGER_NAME, logging::Level::Warning, "probe message");
    const std::string text = read_file(run.root / config::LOG_FILENAME);
    REQUIRE(text.find("probe message") != std::string::npos);
    REQUIRE(text.find("WARNING") != std::string::npos);
    REQUIRE(text.find(config::LOGGER_NAME) != std::string::npos);
}

TEST_CASE("configure logging is idempotent", "[config]") {
    FrozenRun run(true);
    config::configure_logging();
    config::configure_logging();
    logging::log(config::LOGGER_NAME, logging::Level::Warning, "probe message");
    const std::string text = read_file(run.root / config::LOG_FILENAME);
    REQUIRE(count_occurrences(text, "probe message") == 1);
}

TEST_CASE("unusable log path falls back to a null sink", "[config]") {
    FrozenRun run;
    const auto blocker = run.tmp.write("not-a-directory", "");
    config::set_log_file_path_for_testing(blocker / config::LOG_FILENAME);
    config::configure_logging();
    REQUIRE(logging::has_sinks());
    logging::log(config::LOGGER_NAME, logging::Level::Warning, "goes nowhere");
}

TEST_CASE("the shipped config reproduces the built-in defaults", "[config]") {
    SourceRun run;
    REQUIRE(fs::is_regular_file(config::config_file_path()));
    test_util::LogCapture capture;
    REQUIRE(config::load_app_config() == config::default_app_config());
    REQUIRE(capture.messages.empty());
}

TEST_CASE("every ui-facing key has a range", "[config]") {
    const auto& ranges = config::param_ranges();
    for (const char* key : {"similarity_threshold", "time_threshold", "chunk_size",
                            "candidate_window_width_percent"}) {
        CAPTURE(key);
        const auto it = ranges.find(key);
        REQUIRE(it != ranges.end());
        REQUIRE(it->second.low < it->second.high);
    }
}

TEST_CASE("defaults sit inside their own range", "[config]") {
    const auto& ranges = config::param_ranges();
    const auto& defaults = config::default_app_config().matcher;
    const std::vector<std::pair<std::string, double>> values = {
        {"similarity_threshold", defaults.similarity_threshold},
        {"time_threshold", defaults.time_threshold},
        {"chunk_size", static_cast<double>(defaults.chunk_size)},
        {"candidate_window_width_percent",
         static_cast<double>(defaults.candidate_window_width_percent)},
    };
    for (const auto& [key, value] : values) {
        CAPTURE(key);
        const auto& range = ranges.at(key);
        REQUIRE(value >= range.low);
        REQUIRE(value <= range.high);
    }
}