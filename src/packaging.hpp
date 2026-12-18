#pragma once

#include <cstdint>
#include <filesystem>
#include <functional>
#include <string>
#include <vector>

namespace packaging {

namespace fs = std::filesystem;

enum class Platform { Windows, MacOS, Linux, Other };
Platform current_platform();

inline constexpr const char* DIST_CLEAN_ENV = "COTCHER_CLEAN_DIST";
inline constexpr const char* WINDOWS_SIGN_ENV = "COTCHER_WINDOWS_SIGN";
inline constexpr const char* SIGNTOOL_ENV = "WINDOWS_SIGNTOOL_PATH";
inline constexpr const char* CERT_FILE_ENV = "WINDOWS_SIGN_CERT_FILE";
inline constexpr const char* CERT_PASSWORD_ENV = "WINDOWS_SIGN_CERT_PASSWORD";
inline constexpr const char* CERT_SHA1_ENV = "WINDOWS_SIGN_CERT_SHA1";
inline constexpr const char* TIMESTAMP_URL_ENV = "WINDOWS_SIGN_TIMESTAMP_URL";
inline constexpr const char* DEFAULT_TIMESTAMP_URL = "http://timestamp.digicert.com";
inline constexpr const char* AUTHOR_SIGNATURE = "Y\xc3\xa1ng X\xc4\xabnb\xc4\xabn";

struct CommandResult {
    bool ok = false;
    std::string output;
};

// Injectable seams replace the Python mocks: platform identity, environment
// lookup, tool discovery, file removal and child-process execution. The default
// hooks talk to the real system; tests override only what they pin.
struct Hooks {
    Platform platform = current_platform();
    std::function<std::string(const std::string&)> getenv;
    std::function<bool(const std::string&)> which;
    // Returns false and fills err when removal fails (open handle, read-only).
    std::function<bool(const fs::path&, std::string& err)> remove;
    std::function<CommandResult(const std::vector<std::string>&)> run;
};
Hooks default_hooks();

bool env_flag_enabled(const std::string& name, const Hooks& hooks = default_hooks());
bool is_dist_cleanup_enabled(const Hooks& hooks = default_hooks());
bool is_windows_sign_enabled(const Hooks& hooks = default_hooks());

// Never-loaded leftovers only; extension modules and shared libraries stay
// because a deployed bundle needs them on disk.
std::vector<fs::path> collect_leftovers(const fs::path& dist);

std::string clean_build_files(const fs::path& root, const Hooks& hooks = default_hooks());
std::string clean_unnecessary_files(const fs::path& dist, const Hooks& hooks = default_hooks());
std::string analyze_dist_size(const fs::path& dist);

struct IconResult {
    std::string path;
    std::string output;
};
IconResult prepare_windows_icon_ico(const fs::path& ico_path, const Hooks& hooks = default_hooks());
IconResult prepare_macos_icon_icns(const fs::path& svg_path, const fs::path& icns_path,
                                  const Hooks& hooks = default_hooks());

struct SignResult {
    bool ok = false;
    std::string output;
};
SignResult sign_windows_executable(const fs::path& exe_path, const Hooks& hooks = default_hooks());

// --- ICU data trimming (Windows) ---
// Carve the ICU .dat package out of a data DLL's PE image: returns the raw
// bytes of the section holding the package (magic 0x27da + "CmnD"), or empty
// if the image is not a PE DLL carrying an ICU package.
std::vector<std::uint8_t> carve_icu_package(const std::vector<std::uint8_t>& image);

// Whitelist of ICU data items Cotcher needs: break iterators (incl. CJK
// dictionaries), algorithmic Unicode data, global tables, and root/en/zh
// locales. Everything else (other locales, .cnv converters, translit,
// stringprep) is dropped.
bool icu_item_kept(const std::string& item);
std::vector<std::string> icu_items_to_remove(const std::vector<std::string>& items);

struct IcuTrimResult {
    bool ok = false;
    std::string output;
};
// Rebuild a smaller libicudt*.dll beside the deployed executable using
// icupkg/genccode/gcc. Windows-only; a no-op success elsewhere.
IcuTrimResult trim_icu_data(const fs::path& dll_path, const Hooks& hooks = default_hooks());

}  // namespace packaging