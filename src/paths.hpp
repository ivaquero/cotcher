#pragma once

#include <filesystem>
#include <string>

namespace paths {

std::filesystem::path executable_path();
// Empty path resets to the real executable location.
void set_executable_path_for_testing(const std::filesystem::path& path);

// Source runs resolve assets from the repository root (COTCHER_ASSET_DIR);
// a deployed build finds config/defaults.toml beside the executable (or in
// Contents/Resources inside a macOS .app) and uses that directory instead.
std::filesystem::path asset_base_dir();
void set_asset_base_dir_for_testing(const std::filesystem::path& path);

std::filesystem::path resolve_asset_path(const std::string& relative_path);

// Whether the executable sits in a deployed layout (config/ beside it).
bool is_deployed();

}  // namespace paths