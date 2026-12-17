#pragma once

#include <functional>
#include <string>

namespace logging {

enum class Level { Debug, Info, Warning, Error };

const char* level_name(Level level);

struct Record {
    std::string logger;
    Level level;
    std::string message;
};

using Sink = std::function<void(const Record&)>;

// Sinks mirror the handlers attached to Python's "cotcher" logger tree.
void add_sink(Sink sink);
void clear_sinks();
bool has_sinks();

// A windowed build has no stderr; tests can force either state.
void set_stderr_available_for_testing(bool available);
bool stderr_available();

void log(const std::string& logger, Level level, const std::string& message);
void logf(const std::string& logger, Level level, const char* fmt, ...);

}  // namespace logging