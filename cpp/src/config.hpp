#pragma once

#include <filesystem>
#include <map>
#include <string>

namespace config {

inline constexpr const char* APP_CONFIG_FILENAME = "config.toml";
inline constexpr const char* LOGGER_NAME = "cotcher";
inline constexpr const char* LOG_FILENAME = "cotcher.log";
inline constexpr const char* LOG_SUBDIR = "logs";
inline constexpr std::size_t LOG_MAX_BYTES = 512 * 1024;
inline constexpr int LOG_BACKUP_COUNT = 3;

struct MatcherConfig {
    double similarity_threshold;
    double time_threshold;
    int chunk_size;
    int candidate_window_width_percent;

    bool operator==(const MatcherConfig&) const = default;
};

struct UiConfig {
    bool auto_paste_enabled;
    bool always_on_top;

    bool operator==(const UiConfig&) const = default;
};

struct WindowConfig {
    int width;
    int height;
    int min_width;
    int min_height;
    int right_margin;

    bool operator==(const WindowConfig&) const = default;
};

struct RuntimeConfig {
    int clipboard_poll_interval;
    int match_debounce;

    bool operator==(const RuntimeConfig&) const = default;
};

struct AppConfig {
    MatcherConfig matcher;
    UiConfig ui;
    WindowConfig window;
    RuntimeConfig runtime;

    bool operator==(const AppConfig&) const = default;
};

const AppConfig& default_app_config();

struct Range {
    double low;
    double high;
};

// The one authority for the four UI-facing bounds (ratios, seconds, characters).
const std::map<std::string, Range>& param_ranges();

std::filesystem::path config_file_path();
std::filesystem::path log_file_path();
void set_log_file_path_for_testing(const std::filesystem::path& path);

// Rotating file diagnostics; idempotent, and an unusable path disables logging
// instead of keeping the window from opening.
void configure_logging();

AppConfig load_app_config();

}  // namespace config