#include "encoding.hpp"

#include <fstream>
#include <stdexcept>
#include <vector>

#include "text.hpp"

#ifdef _WIN32
#include <windows.h>
#else
#include <iconv.h>
#include <langinfo.h>
#endif

namespace encoding {
namespace {

#ifdef _WIN32
// Strict decode through a Windows code page; false when any byte is invalid.
bool codepage_decode(UINT codepage, const std::string& bytes, std::u32string& out) {
    if (bytes.empty()) {
        out.clear();
        return true;
    }
    int units = MultiByteToWideChar(codepage, MB_ERR_INVALID_CHARS, bytes.data(),
                                    static_cast<int>(bytes.size()), nullptr, 0);
    if (units <= 0) {
        return false;
    }
    std::vector<wchar_t> wide(static_cast<std::size_t>(units));
    if (MultiByteToWideChar(codepage, MB_ERR_INVALID_CHARS, bytes.data(),
                            static_cast<int>(bytes.size()), wide.data(), units) <= 0) {
        return false;
    }
    return text::utf16_decode(reinterpret_cast<const char16_t*>(wide.data()), wide.size(), out);
}
#else
bool iconv_decode(const char* codeset, const std::string& bytes, std::u32string& out) {
    iconv_t handle = iconv_open("UTF-8", codeset);
    if (handle == reinterpret_cast<iconv_t>(-1)) {
        return false;
    }
    std::string utf8(bytes.size() * 4 + 16, '\0');
    char* in_ptr = const_cast<char*>(bytes.data());
    std::size_t in_left = bytes.size();
    char* out_ptr = utf8.data();
    std::size_t out_left = utf8.size();
    std::size_t result = iconv(handle, &in_ptr, &in_left, &out_ptr, &out_left);
    iconv_close(handle);
    if (result == static_cast<std::size_t>(-1)) {
        return false;
    }
    utf8.resize(utf8.size() - out_left);
    return text::utf8_decode(utf8, out);
}
#endif

bool utf16_bytes_decode(const std::string& bytes, std::u32string& out) {
    if ((bytes.size() - 2) % 2 != 0) {
        return false;
    }
    const bool little = bytes[0] == '\xFF';
    std::vector<char16_t> units((bytes.size() - 2) / 2);
    for (std::size_t i = 0; i < units.size(); ++i) {
        auto lo = static_cast<unsigned char>(bytes[2 + i * 2]);
        auto hi = static_cast<unsigned char>(bytes[3 + i * 2]);
        units[i] = little ? static_cast<char16_t>(lo | (hi << 8))
                          : static_cast<char16_t>(hi | (lo << 8));
    }
    return text::utf16_decode(units.data(), units.size(), out);
}

}  // namespace

std::u32string read_text_file(const std::filesystem::path& path) {
    std::ifstream stream(path, std::ios::binary);
    if (!stream) {
        throw std::runtime_error("Cannot open file: " + path.string());
    }
    std::string bytes((std::istreambuf_iterator<char>(stream)), std::istreambuf_iterator<char>());

    std::u32string out;
    if (bytes.size() >= 2 &&
        ((bytes[0] == '\xFF' && bytes[1] == '\xFE') || (bytes[0] == '\xFE' && bytes[1] == '\xFF'))) {
        if (utf16_bytes_decode(bytes, out)) {
            return out;
        }
        out.clear();
    }

    // utf-8-sig: strict UTF-8 that also drops a leading BOM.
    std::string_view view = bytes;
    if (view.size() >= 3 && view.substr(0, 3) == "\xEF\xBB\xBF") {
        view.remove_prefix(3);
    }
    if (text::utf8_decode(view, out)) {
        return out;
    }
    out.clear();

#ifdef _WIN32
    if (codepage_decode(54936, bytes, out)) {  // GB18030
        return out;
    }
    out.clear();
    if (codepage_decode(GetACP(), bytes, out)) {
        return out;
    }
#else
    if (iconv_decode("GB18030", bytes, out)) {
        return out;
    }
    out.clear();
    if (iconv_decode(nl_langinfo(CODESET), bytes, out)) {
        return out;
    }
#endif
    out.clear();
    return text::utf8_decode_lossy(bytes);
}

}  // namespace encoding