#include "config.hpp"

#include <chrono>
#include <cmath>
#include <cstdio>
#include <ctime>
#include <fstream>

#include <toml++/toml.hpp>

#include "logging.hpp"
#include "paths.hpp"

namespace config {
namespace {

const char* LOGGER = "cotcher.config";

std::filesystem::path& log_override() {
    static std::filesystem::path value;
    return value;
}

const toml::table* config_table(const toml::table& source, const char* key) {
    const auto view = source[key];
    if (const auto* table = view.as_table()) {
        return table;
    }
    if (view) {
        logging::logf(LOGGER, logging::Level::Warning, "Config section [%s] is not a table", key);
    }
    return nullptr;
}

double read_number(const toml::table* source, const char* key, double fallback, double low,
                   double high) {
    if (!source) {
        return fallback;
    }
    const auto view = (*source)[key];
    if (!view) {
        return fallback;
    }
    if (view.is_boolean() || !view.is_number()) {
        logging::logf(LOGGER, logging::Level::Warning,
                      "Config value %s has unexpected type, using %g", key, fallback);
        return fallback;
    }
    const double value = view.is_integer() ? static_cast<double>(*view.value<int64_t>())
                                           : *view.value<double>();
    const double clamped = std::min(high, std::max(low, value));
    if (clamped != value) {
        logging::logf(LOGGER, logging::Level::Warning,
                      "Config value %s = %g out of [%g, %g], clamped to %g", key, value, low,
                      high, clamped);
    }
    return clamped;
}

double read_float(const toml::table* source, const char* key, double fallback, double low,
                  double high) {
    return read_number(source, key, fallback, low, high);
}

int read_int(const toml::table* source, const char* key, int fallback, double low, double high) {
    return static_cast<int>(read_number(source, key, static_cast<double>(fallback), low, high));
}

bool read_bool(const toml::table* source, const char* key, bool fallback) {
    if (!source) {
        return fallback;
    }
    const auto view = (*source)[key];
    if (!view) {
        return fallback;
    }
    if (view.is_boolean()) {
        return *view.value<bool>();
    }
    logging::logf(LOGGER, logging::Level::Warning,
                  "Config value %s has unexpected type, using %s", key,
                  fallback ? "true" : "false");
    return fallback;
}

// Python's round(x, 2): correctly-rounded decimal conversion of the exact
// binary value, which printf("%.2f") performs on both UCRT and glibc.
double round2(double value) {
    char buffer[64];
    std::snprintf(buffer, sizeof(buffer), "%.2f", value);
    return std::strtod(buffer, nullptr);
}

class RotatingFileSink {
public:
    explicit RotatingFileSink(std::filesystem::path path) : path_(std::move(path)) {
        stream_.open(path_, std::ios::app);
    }

    void operator()(const logging::Record& record) {
        if (!stream_) {
            return;
        }
        const std::string line = format(record);
        if (static_cast<std::size_t>(stream_.tellp()) + line.size() > LOG_MAX_BYTES) {
            rotate();
        }
        stream_ << line;
        stream_.flush();
    }

private:
    static std::string format(const logging::Record& record) {
        char timestamp[32];
        const auto now = std::chrono::system_clock::now();
        const std::time_t seconds = std::chrono::system_clock::to_time_t(now);
        std::tm tm{};
#ifdef _WIN32
        localtime_s(&tm, &seconds);
#else
        localtime_r(&seconds, &tm);
#endif
        std::strftime(timestamp, sizeof(timestamp), "%Y-%m-%d %H:%M:%S", &tm);
        return std::string(timestamp) + " " + logging::level_name(record.level) + " " +
               record.logger + ": " + record.message + "\n";
    }

    void rotate() {
        stream_.close();
        std::error_code ec;
        for (int i = LOG_BACKUP_COUNT - 1; i >= 1; --i) {
            const auto from = path_.string() + "." + std::to_string(i);
            const auto to = path_.string() + "." + std::to_string(i + 1);
            std::filesystem::rename(from, to, ec);
        }
        std::filesystem::rename(path_, path_.string() + ".1", ec);
        stream_.open(path_, std::ios::out | std::ios::trunc);
    }

    std::filesystem::path path_;
    std::ofstream stream_;
};

}  // namespace

const AppConfig& default_app_config() {
    static const AppConfig defaults = {
        {0.8, 20.0, 100, 100},
        {false, true},
        {500, 750, 380, 550, 24},
        {500, 500},
    };
    return defaults;
}

const std::map<std::string, Range>& param_ranges() {
    static const std::map<std::string, Range> ranges = {
        {"similarity_threshold", {0.01, 1.0}},
        {"time_threshold", {1.0, 60.0}},
        {"chunk_size", {50, 2000}},
        {"candidate_window_width_percent", {50, 200}},
    };
    return ranges;
}

std::filesystem::path config_file_path() {
    const auto exe = paths::executable_path();
    if (!exe.empty()) {
        const auto beside = exe.parent_path() / APP_CONFIG_FILENAME;
        std::error_code ec;
        if (std::filesystem::is_regular_file(beside, ec)) {
            return beside;
        }
    }
    return paths::resolve_asset_path(APP_CONFIG_FILENAME);
}

std::filesystem::path log_file_path() {
    if (!log_override().empty()) {
        return log_override();
    }
    if (paths::is_deployed()) {
        return paths::executable_path().parent_path() / LOG_FILENAME;
    }
    return paths::resolve_asset_path(LOG_SUBDIR) / LOG_FILENAME;
}

void set_log_file_path_for_testing(const std::filesystem::path& path) {
    log_override() = path;
}

void configure_logging() {
    if (logging::has_sinks()) {
        return;
    }
    try {
        const auto path = log_file_path();
        std::filesystem::create_directories(path.parent_path());
        auto sink = std::make_shared<RotatingFileSink>(path);
        logging::add_sink([sink](const logging::Record& record) { (*sink)(record); });
    } catch (...) {
        // A read-only install directory must not stop the program from starting.
        logging::add_sink([](const logging::Record&) {});
    }
}

AppConfig load_app_config() {
    const auto path = config_file_path();
    toml::table source;
    std::error_code ec;
    if (std::filesystem::is_regular_file(path, ec)) {
        try {
            source = toml::parse_file(path.string());
        } catch (const toml::parse_error& error) {
            logging::logf(LOGGER, logging::Level::Error, "Failed to read config file %s: %s",
                          path.string().c_str(), std::string(error.description()).c_str());
        }
    } else {
        logging::logf(LOGGER, logging::Level::Warning,
                      "Config file not found at %s, using built-in defaults",
                      path.string().c_str());
    }

    const toml::table* mt = config_table(source, "matcher");
    const toml::table* ui = config_table(source, "ui");
    const toml::table* wn = config_table(source, "window");
    const toml::table* rt = config_table(source, "runtime");
    const AppConfig& defaults = default_app_config();
    const auto& ranges = param_ranges();

    const auto range = [&](const char* key) { return ranges.at(key); };
    const auto md = defaults.matcher;
    const auto wd = defaults.window;
    const auto rd = defaults.runtime;

    const int width = read_int(wn, "width", wd.width, 200, 10000);
    const int height = read_int(wn, "height", wd.height, 200, 10000);
    const int min_width = std::min(width, read_int(wn, "min_width", wd.min_width, 100, 10000));
    const int min_height = std::min(height, read_int(wn, "min_height", wd.min_height, 100, 10000));

    const auto sim_range = range("similarity_threshold");
    const double sim = round2(read_float(mt, "similarity_threshold", md.similarity_threshold,
                                         sim_range.low, sim_range.high));
    const auto tm_range = range("time_threshold");
    // Whole seconds: round here so the widget and the matcher agree.
    const double tm = std::nearbyint(read_float(mt, "time_threshold", md.time_threshold,
                                                tm_range.low, tm_range.high));
    const auto ck_range = range("chunk_size");
    const int chunk = read_int(mt, "chunk_size", md.chunk_size, ck_range.low, ck_range.high);
    const auto pct_range = range("candidate_window_width_percent");
    const int pct = read_int(mt, "candidate_window_width_percent",
                             md.candidate_window_width_percent, pct_range.low, pct_range.high);

    return AppConfig{
        {sim, tm, chunk, pct},
        {read_bool(ui, "auto_paste_enabled", defaults.ui.auto_paste_enabled),
         read_bool(ui, "always_on_top", defaults.ui.always_on_top)},
        {width, height, min_width, min_height, read_int(wn, "right_margin", wd.right_margin, 0, 500)},
        {read_int(rt, "clipboard_poll_interval", rd.clipboard_poll_interval, 50, 60000),
         read_int(rt, "match_debounce", rd.match_debounce, 1, 60000)},
    };
}

}  // namespace config