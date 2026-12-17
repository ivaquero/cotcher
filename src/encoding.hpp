#pragma once

#include <filesystem>
#include <string>

namespace encoding {

// Read a text file, tolerating UTF-8/GBK/UTF-16 and a stray BOM. The final
// lossy pass guarantees the file opens even when a few bytes are undecodable.
// Throws std::runtime_error when the file cannot be opened at all.
std::u32string read_text_file(const std::filesystem::path& path);

}  // namespace encoding