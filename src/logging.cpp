#include "logging.hpp"

#include <cstdarg>
#include <cstdio>
#include <mutex>
#include <optional>
#include <vector>

#ifdef _WIN32
#include <windows.h>
#endif

namespace logging {
namespace {

std::mutex& mutex() {
    static std::mutex m;
    return m;
}

std::vector<Sink>& sinks() {
    static std::vector<Sink> list;
    return list;
}

std::optional<bool>& stderr_override() {
    static std::optional<bool> value;
    return value;
}

}  // namespace

const char* level_name(Level level) {
    switch (level) {
        case Level::Debug: return "DEBUG";
        case Level::Info: return "INFO";
        case Level::Warning: return "WARNING";
        case Level::Error: return "ERROR";
    }
    return "INFO";
}

void add_sink(Sink sink) {
    std::lock_guard lock(mutex());
    sinks().push_back(std::move(sink));
}

void clear_sinks() {
    std::lock_guard lock(mutex());
    sinks().clear();
}

bool has_sinks() {
    std::lock_guard lock(mutex());
    return !sinks().empty();
}

void set_stderr_available_for_testing(bool available) {
    std::lock_guard lock(mutex());
    stderr_override() = available;
}

bool stderr_available() {
    {
        std::lock_guard lock(mutex());
        if (stderr_override().has_value()) {
            return *stderr_override();
        }
    }
#ifdef _WIN32
    HANDLE handle = GetStdHandle(STD_ERROR_HANDLE);
    return handle != nullptr && handle != INVALID_HANDLE_VALUE;
#else
    return true;
#endif
}

void log(const std::string& logger, Level level, const std::string& message) {
    std::vector<Sink> copy;
    {
        std::lock_guard lock(mutex());
        copy = sinks();
    }
    if (!copy.empty()) {
        Record record{logger, level, message};
        for (const auto& sink : copy) {
            sink(record);
        }
        return;
    }
    // logging.lastResort: with no handler, warnings and worse reach stderr.
    if (level >= Level::Warning && stderr_available()) {
        std::fprintf(stderr, "%s\n", message.c_str());
    }
}

void logf(const std::string& logger, Level level, const char* fmt, ...) {
    va_list args;
    va_start(args, fmt);
    va_list copy;
    va_copy(copy, args);
    int needed = std::vsnprintf(nullptr, 0, fmt, copy);
    va_end(copy);
    std::string message;
    if (needed > 0) {
        message.resize(static_cast<std::size_t>(needed));
        std::vsnprintf(message.data(), message.size() + 1, fmt, args);
    }
    va_end(args);
    log(logger, level, message);
}

}  // namespace logging