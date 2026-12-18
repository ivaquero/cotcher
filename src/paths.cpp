#include "paths.hpp"

#ifdef _WIN32
#include <windows.h>
#elif defined(__APPLE__)
#include <mach-o/dyld.h>
#elif defined(__linux__)
#include <unistd.h>
#endif

namespace paths {
namespace {

std::filesystem::path& exe_override() {
    static std::filesystem::path value;
    return value;
}

std::filesystem::path& asset_override() {
    static std::filesystem::path value;
    return value;
}

// Where a deployed build keeps config/: beside the executable, except inside a
// macOS .app bundle where it lives in Contents/Resources.
std::filesystem::path deployed_candidate_dir() {
    const auto exe = executable_path();
    if (exe.empty()) {
        return {};
    }
#ifdef __APPLE__
    const auto macos_dir = exe.parent_path();
    const auto contents = macos_dir.parent_path();
    if (macos_dir.filename() == "MacOS" && contents.filename() == "Contents") {
        return contents / "Resources";
    }
#endif
    return exe.parent_path();
}

}  // namespace

std::filesystem::path executable_path() {
    if (!exe_override().empty()) {
        return exe_override();
    }
#ifdef _WIN32
    wchar_t buffer[MAX_PATH * 4];
    DWORD length = GetModuleFileNameW(nullptr, buffer, static_cast<DWORD>(std::size(buffer)));
    if (length > 0 && length < std::size(buffer)) {
        return std::filesystem::path(std::wstring(buffer, length));
    }
#elif defined(__APPLE__)
    char buffer[4096];
    uint32_t size = sizeof(buffer);
    if (_NSGetExecutablePath(buffer, &size) == 0) {
        return std::filesystem::path(buffer);
    }
#elif defined(__linux__)
    char buffer[4096];
    const ssize_t length = ::readlink("/proc/self/exe", buffer, sizeof(buffer) - 1);
    if (length > 0) {
        buffer[length] = '\0';
        return std::filesystem::path(buffer);
    }
#endif
    return {};
}

void set_executable_path_for_testing(const std::filesystem::path& path) {
    exe_override() = path;
}

bool is_deployed() {
    const auto dir = deployed_candidate_dir();
    if (dir.empty()) {
        return false;
    }
    std::error_code ec;
    return std::filesystem::is_regular_file(dir / "config" / "defaults.toml", ec);
}

std::filesystem::path asset_base_dir() {
    if (!asset_override().empty()) {
        return asset_override();
    }
    if (is_deployed()) {
        return deployed_candidate_dir();
    }
    return std::filesystem::path(COTCHER_ASSET_DIR);
}

void set_asset_base_dir_for_testing(const std::filesystem::path& path) {
    asset_override() = path;
}

std::filesystem::path resolve_asset_path(const std::string& relative_path) {
    return asset_base_dir() / relative_path;
}

}  // namespace paths