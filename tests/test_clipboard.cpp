#include <catch2/catch_test_macros.hpp>

#include <chrono>

#include "clipboard_monitor.hpp"

namespace {

double monotonic_seconds() {
    return std::chrono::duration<double>(std::chrono::steady_clock::now().time_since_epoch())
        .count();
}

void arm(clipboard::ClipboardMonitor& monitor, const std::u32string& text,
         double window_seconds = 5.0) {
    monitor.suppressed_text = text;
    monitor.suppressed_until = monotonic_seconds() + window_seconds;
}

}  // namespace

TEST_CASE("matching text is suppressed once then released", "[clipboard]") {
    clipboard::ClipboardMonitor monitor(500);
    arm(monitor, U"matched result");
    REQUIRE(monitor.is_suppressed_text(U"matched result"));
    REQUIRE_FALSE(monitor.is_suppressed_text(U"matched result"));
    REQUIRE(monitor.suppressed_text.empty());
    REQUIRE(monitor.suppressed_until == 0.0);
}

TEST_CASE("expired window clears the entry", "[clipboard]") {
    clipboard::ClipboardMonitor monitor(500);
    arm(monitor, U"matched result", -1.0);
    REQUIRE_FALSE(monitor.is_suppressed_text(U"matched result"));
    REQUIRE(monitor.suppressed_text.empty());
    REQUIRE(monitor.suppressed_until == 0.0);
}

TEST_CASE("different text releases the entry", "[clipboard]") {
    clipboard::ClipboardMonitor monitor(500);
    arm(monitor, U"matched result");
    REQUIRE_FALSE(monitor.is_suppressed_text(U"something else"));
    REQUIRE(monitor.suppressed_text.empty());
    REQUIRE(monitor.suppressed_until == 0.0);
    REQUIRE_FALSE(monitor.is_suppressed_text(U"matched result"));
}

TEST_CASE("interval has a lower bound", "[clipboard]") {
    clipboard::ClipboardMonitor monitor(10);
    REQUIRE(monitor.monitor_interval == 50);
}

TEST_CASE("interval is converted to an integer", "[clipboard]") {
    clipboard::ClipboardMonitor monitor(750.9);
    REQUIRE(monitor.monitor_interval == 750);
}