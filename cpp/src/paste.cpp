#include "paste.hpp"

#include <chrono>
#include <cstdio>
#include <thread>

#include "logging.hpp"

#ifdef _WIN32
#include <windows.h>
#endif

namespace paste {
namespace {

const char* LOGGER = "cotcher.paste";

}  // namespace

bool auto_paste() {
#ifdef _WIN32
    // Post Win32 key events directly; a short pause between events gives the
    // target window's input loop time to see the chord as Ctrl+V.
    constexpr DWORD key_gap_ms = 10;
    keybd_event(VK_CONTROL, 0, 0, 0);
    std::this_thread::sleep_for(std::chrono::milliseconds(key_gap_ms));
    keybd_event('V', 0, 0, 0);
    std::this_thread::sleep_for(std::chrono::milliseconds(key_gap_ms));
    keybd_event('V', 0, KEYEVENTF_KEYUP, 0);
    std::this_thread::sleep_for(std::chrono::milliseconds(key_gap_ms));
    keybd_event(VK_CONTROL, 0, KEYEVENTF_KEYUP, 0);
    return true;
#elif defined(__APPLE__)
    // The command is a fixed literal; no user input reaches the shell.
    FILE* pipe = popen(
        "/usr/bin/osascript -e 'tell application \"System Events\" to keystroke \"v\" "
        "using command down' 2>/dev/null",
        "r");
    if (!pipe) {
        logging::log(LOGGER, logging::Level::Error, "Auto paste failed: popen returned null");
        return false;
    }
    const int status = pclose(pipe);
    return status == 0;
#else
    return false;
#endif
}

}  // namespace paste