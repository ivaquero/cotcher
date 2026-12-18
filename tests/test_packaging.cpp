#include <catch2/catch_test_macros.hpp>

#include <map>
#include <string>

#include "packaging.hpp"
#include "test_util.hpp"

namespace fs = std::filesystem;
using packaging::Hooks;
using packaging::Platform;

namespace {

Hooks make_hooks(Platform platform, std::map<std::string, std::string> env = {}) {
    Hooks hooks = packaging::default_hooks();
    hooks.platform = platform;
    hooks.getenv = [env](const std::string& name) -> std::string {
        const auto it = env.find(name);
        return it == env.end() ? std::string() : it->second;
    };
    return hooks;
}

fs::path make_file(const fs::path& path, std::size_t size = 16) {
    fs::create_directories(path.parent_path());
    std::ofstream stream(path, std::ios::binary);
    const std::string bytes(size, 'x');
    stream.write(bytes.data(), static_cast<std::streamsize>(bytes.size()));
    return path;
}

bool contains(const std::string& haystack, const std::string& needle) {
    return haystack.find(needle) != std::string::npos;
}

}  // namespace

TEST_CASE("env flags accept the same spellings and default to off", "[packaging]") {
    for (const char* name : {packaging::DIST_CLEAN_ENV, packaging::WINDOWS_SIGN_ENV}) {
        const auto reader = [&](const std::string& value) {
            return packaging::env_flag_enabled(name, make_hooks(Platform::Windows, {{name, value}}));
        };
        REQUIRE_FALSE(reader(""));
        for (const char* value : {"1", "true", "TRUE", " yes ", "on"}) {
            REQUIRE(reader(value));
        }
        for (const char* value : {"0", "no", "off", "maybe"}) {
            REQUIRE_FALSE(reader(value));
        }
        // Unset defaults to off.
        REQUIRE_FALSE(packaging::env_flag_enabled(name, make_hooks(Platform::Windows)));
    }
}

TEST_CASE("clean_build_files removes known artifact directories", "[packaging]") {
    test_util::TempDir temp;
    const fs::path root = temp.path();
    for (const char* name : {"build", "dist", "__pycache__"}) {
        make_file(root / name / "leftover.bin");
    }
    const fs::path keep = make_file(root / "config.toml");

    const std::string out = packaging::clean_build_files(root);

    for (const char* name : {"build", "dist", "__pycache__"}) {
        REQUIRE_FALSE(fs::exists(root / name));
    }
    REQUIRE(fs::exists(keep));
    REQUIRE(contains(out, "Deleted: dist"));
}

TEST_CASE("clean_unnecessary_files missing dist is a no-op", "[packaging]") {
    test_util::TempDir temp;
    const std::string out =
        packaging::clean_unnecessary_files(temp.path() / "dist", make_hooks(Platform::Windows));
    REQUIRE(out.empty());
}

TEST_CASE("clean_unnecessary_files default pass only reports", "[packaging]") {
    test_util::TempDir temp;
    const fs::path dist = temp.path() / "dist";
    const std::vector<fs::path> leftovers = {
        make_file(dist / "__pycache__" / "main.cpython-314.pyc"),
        make_file(dist / "cotcher.dSYM" / "Contents" / "Info.plist"),
        make_file(dist / "cotcher.pdb"),
        make_file(dist / "cotcher-2.0.dist-info" / "METADATA"),
    };
    const std::string out = packaging::clean_unnecessary_files(dist, make_hooks(Platform::Windows));
    for (const auto& path : leftovers) {
        REQUIRE(fs::exists(path));
    }
    REQUIRE(contains(out, "would remove:"));
    REQUIRE(contains(out, packaging::DIST_CLEAN_ENV));
}

TEST_CASE("clean_unnecessary_files enabled pass removes them", "[packaging]") {
    test_util::TempDir temp;
    const fs::path dist = temp.path() / "dist";
    const fs::path leftover = make_file(dist / "__pycache__" / "main.cpython-314.pyc");
    const std::string out = packaging::clean_unnecessary_files(
        dist, make_hooks(Platform::Windows, {{packaging::DIST_CLEAN_ENV, "1"}}));
    REQUIRE_FALSE(fs::exists(leftover));
    REQUIRE(contains(out, "unnecessary files"));
}

TEST_CASE("clean_unnecessary_files warns on an unremovable target", "[packaging]") {
    test_util::TempDir temp;
    const fs::path dist = temp.path() / "dist";
    make_file(dist / "cotcher.pdb");
    Hooks hooks = make_hooks(Platform::Windows, {{packaging::DIST_CLEAN_ENV, "1"}});
    hooks.remove = [](const fs::path&, std::string& err) {
        err = "locked by test";
        return false;
    };
    const std::string out = packaging::clean_unnecessary_files(dist, hooks);
    REQUIRE(contains(out, "Warning: could not remove"));
    REQUIRE(contains(out, "locked by test"));
}

TEST_CASE("clean_unnecessary_files never targets runtime libraries", "[packaging]") {
    test_util::TempDir temp;
    const fs::path dist = temp.path() / "dist";
    const std::vector<fs::path> survivors = {
        make_file(dist / "Qt6Test.dll"),
        make_file(dist / "cotcher.exe"),
        make_file(dist / "cotcher"),
        make_file(dist / "_internal" / "python314.dll"),
        make_file(dist / "_internal" / "libQt6Core.so"),
        make_file(dist / "_internal" / "libQt6Core.dylib"),
        make_file(dist / "_internal" / "python3.dll"),
    };
    const fs::path doomed = make_file(dist / "__pycache__" / "junk.pyc");
    packaging::clean_unnecessary_files(dist,
                                       make_hooks(Platform::Windows, {{packaging::DIST_CLEAN_ENV, "1"}}));
    for (const auto& path : survivors) {
        REQUIRE(fs::exists(path));
    }
    REQUIRE_FALSE(fs::exists(doomed));
}

TEST_CASE("analyze_dist_size missing dist is a no-op", "[packaging]") {
    test_util::TempDir temp;
    REQUIRE(packaging::analyze_dist_size(temp.path() / "dist").empty());
}

TEST_CASE("analyze_dist_size empty dist reports an empty bundle", "[packaging]") {
    test_util::TempDir temp;
    const fs::path dist = temp.path() / "dist";
    fs::create_directories(dist);
    REQUIRE(contains(packaging::analyze_dist_size(dist), "Total dist size: 0.0 MB"));
}

TEST_CASE("analyze_dist_size reports size, largest files and every hint", "[packaging]") {
    test_util::TempDir temp;
    const fs::path dist = temp.path() / "dist";
    make_file(dist / "cotcher.exe", 4096);
    make_file(dist / "numpy" / "core" / "libopenblas.dll", 6 * 1024 * 1024);
    make_file(dist / "cotcher.pdb", 128);
    make_file(dist / "docs" / "manual.txt");
    const std::string out = packaging::analyze_dist_size(dist);
    REQUIRE(contains(out, "Largest files:"));
    REQUIRE(contains(out, "libopenblas.dll"));
    REQUIRE(contains(out, "Consider excluding large scientific libraries"));
    REQUIRE(contains(out, "Found 1 debug symbol files that can be removed"));
    REQUIRE(contains(out, "Found 1 potentially unnecessary files"));
}

TEST_CASE("analyze_dist_size matches library names on whole path parts", "[packaging]") {
    test_util::TempDir temp;
    const fs::path dist = temp.path() / "dist";
    make_file(dist / "Qt6Test.dll", 8 * 1024 * 1024);
    const std::string out = packaging::analyze_dist_size(dist);
    REQUIRE_FALSE(contains(out, "Consider excluding large scientific libraries"));
    REQUIRE_FALSE(contains(out, "Found 1 potentially unnecessary files"));
}

TEST_CASE("windows icon is skipped off windows", "[packaging]") {
    test_util::TempDir temp;
    const auto result =
        packaging::prepare_windows_icon_ico(temp.path() / "icon.ico", make_hooks(Platform::MacOS));
    REQUIRE(result.path.empty());
}

TEST_CASE("windows icon is returned when present", "[packaging]") {
    test_util::TempDir temp;
    const fs::path icon = make_file(temp.path() / "icon.ico");
    const auto result = packaging::prepare_windows_icon_ico(icon, make_hooks(Platform::Windows));
    REQUIRE(result.path == icon.string());
}

TEST_CASE("windows icon warns when missing", "[packaging]") {
    test_util::TempDir temp;
    const auto result =
        packaging::prepare_windows_icon_ico(temp.path() / "no.ico", make_hooks(Platform::Windows));
    REQUIRE(result.path.empty());
    REQUIRE(contains(result.output, "not found"));
}

TEST_CASE("macos icon is skipped off macos", "[packaging]") {
    test_util::TempDir temp;
    const auto result = packaging::prepare_macos_icon_icns(
        temp.path() / "icon.svg", temp.path() / "icon.icns", make_hooks(Platform::Windows));
    REQUIRE(result.path.empty());
}

TEST_CASE("macos icon reuses an existing icns when the svg is gone", "[packaging]") {
    test_util::TempDir temp;
    const fs::path icns = make_file(temp.path() / "icon.icns");
    const auto result = packaging::prepare_macos_icon_icns(temp.path() / "no.svg", icns,
                                                          make_hooks(Platform::MacOS));
    REQUIRE(result.path == icns.string());
}

TEST_CASE("macos icon warns when the conversion tools are absent", "[packaging]") {
    test_util::TempDir temp;
    const fs::path svg = make_file(temp.path() / "icon.svg");
    Hooks hooks = make_hooks(Platform::MacOS);
    hooks.which = [](const std::string&) { return false; };
    const auto result =
        packaging::prepare_macos_icon_icns(svg, temp.path() / "icon.icns", hooks);
    REQUIRE(result.path.empty());
    REQUIRE(contains(result.output, "missing tools"));
}

TEST_CASE("signing is skipped off windows", "[packaging]") {
    const auto result =
        packaging::sign_windows_executable("dist/cotcher.exe", make_hooks(Platform::MacOS));
    REQUIRE(result.ok);
}

TEST_CASE("signing is skipped unless enabled", "[packaging]") {
    const auto result =
        packaging::sign_windows_executable("dist/cotcher.exe", make_hooks(Platform::Windows));
    REQUIRE(result.ok);
    REQUIRE(contains(result.output, "Skipping Windows code signing"));
}

TEST_CASE("signing fails when the executable is missing", "[packaging]") {
    test_util::TempDir temp;
    const auto result = packaging::sign_windows_executable(
        temp.path() / "dist" / "cotcher.exe",
        make_hooks(Platform::Windows, {{packaging::WINDOWS_SIGN_ENV, "1"}}));
    REQUIRE_FALSE(result.ok);
    REQUIRE(contains(result.output, "not found"));
}

TEST_CASE("signing fails without a certificate", "[packaging]") {
    test_util::TempDir temp;
    const fs::path exe = make_file(temp.path() / "dist" / "cotcher.exe");
    const auto result = packaging::sign_windows_executable(
        exe, make_hooks(Platform::Windows, {{packaging::WINDOWS_SIGN_ENV, "1"}}));
    REQUIRE_FALSE(result.ok);
    REQUIRE(contains(result.output, "no certificate provided"));
}

TEST_CASE("icu whitelist keeps break data, unicode tables and root/en/zh", "[packaging][icu]") {
    for (const char* kept : {"brkitr/cjdict.dict", "brkitr/word.brk", "brkitr/zh.res",
                             "coll/ucadata.icu", "unames.icu", "nfkc.nrm", "confusables.cfu",
                             "root.res", "en.res", "en_US.res", "zh.res", "zh_Hant_TW.res",
                             "curr/zh_Hans.res", "zone/en.res", "coll/root.res",
                             "supplementalData.res", "zoneinfo64.res", "plurals.res",
                             "curr/res_index.res", "lang/pool.res"}) {
        INFO(kept);
        REQUIRE(packaging::icu_item_kept(kept));
    }
    for (const char* dropped : {"fr.res", "ja_JP.res", "curr/de.res", "zone/ar_EG.res",
                                "coll/ko.res", "gb18030-2022.cnv", "windows-936-2000.cnv",
                                "translit/en.res", "rfc3491.spp", "yue.res", "rbnf/fr.res"}) {
        INFO(dropped);
        REQUIRE_FALSE(packaging::icu_item_kept(dropped));
    }
}

TEST_CASE("icu remove list is the complement of the whitelist", "[packaging][icu]") {
    const std::vector<std::string> items = {"root.res", "fr.res", "brkitr/word.brk",
                                            "zh.res", "ja.res", "unames.icu"};
    const auto remove = packaging::icu_items_to_remove(items);
    REQUIRE(remove == std::vector<std::string>{"fr.res", "ja.res"});
}

namespace {

// Minimal PE32+ image with one section whose raw data carries the ICU package
// magic (0x27da at +2, "CmnD" at +12). Exercises the carve parser without a
// real 30 MB data DLL.
std::vector<std::uint8_t> make_pe(const std::vector<std::uint8_t>& raw) {
    const std::size_t raw_ptr = 0x200;
    std::vector<std::uint8_t> img(raw_ptr + raw.size(), 0);
    const auto put16 = [&](std::size_t off, std::uint16_t v) {
        img[off] = static_cast<std::uint8_t>(v & 0xff);
        img[off + 1] = static_cast<std::uint8_t>(v >> 8);
    };
    const auto put32 = [&](std::size_t off, std::uint32_t v) {
        for (int i = 0; i < 4; ++i) {
            img[off + i] = static_cast<std::uint8_t>((v >> (8 * i)) & 0xff);
        }
    };
    put32(0x3c, 0x80);              // e_lfanew
    img[0x80] = 'P'; img[0x81] = 'E'; img[0x82] = 0; img[0x83] = 0;
    put16(0x84, 0x8664);            // Machine AMD64
    put16(0x86, 1);                 // NumberOfSections
    put16(0x94, 0);                 // SizeOfOptionalHeader (sections follow at 0x98)
    const std::size_t sec = 0x98;
    std::copy_n(".rodata", 8, img.begin() + sec);
    put32(sec + 16, static_cast<std::uint32_t>(raw.size()));  // SizeOfRawData
    put32(sec + 20, static_cast<std::uint32_t>(raw_ptr));     // PointerToRawData
    std::copy(raw.begin(), raw.end(), img.begin() + raw_ptr);
    return img;
}

std::vector<std::uint8_t> icu_raw() {
    std::vector<std::uint8_t> raw(64, 0);
    raw[2] = 0xda; raw[3] = 0x27;
    raw[12] = 'C'; raw[13] = 'm'; raw[14] = 'n'; raw[15] = 'D';
    return raw;
}

}  // namespace

TEST_CASE("carve returns the section holding the ICU package", "[packaging][icu]") {
    const auto raw = icu_raw();
    const auto carved = packaging::carve_icu_package(make_pe(raw));
    REQUIRE(carved == raw);
}

TEST_CASE("carve rejects images without an ICU package", "[packaging][icu]") {
    REQUIRE(packaging::carve_icu_package({}).empty());
    REQUIRE(packaging::carve_icu_package(std::vector<std::uint8_t>(16, 0)).empty());
    auto no_magic = icu_raw();
    no_magic[12] = 'X';  // break the CmnD signature
    REQUIRE(packaging::carve_icu_package(make_pe(no_magic)).empty());
    auto truncated = make_pe(icu_raw());
    truncated.resize(0x90);  // cut off the section table
    REQUIRE(packaging::carve_icu_package(truncated).empty());
}

TEST_CASE("icu trim is skipped off windows", "[packaging][icu]") {
    const auto result = packaging::trim_icu_data("dist/libicudt78.dll", make_hooks(Platform::MacOS));
    REQUIRE(result.ok);
    REQUIRE(result.output.empty());
}

TEST_CASE("icu trim fails when the dll is missing", "[packaging][icu]") {
    test_util::TempDir temp;
    const auto result = packaging::trim_icu_data(temp.path() / "libicudt78.dll",
                                                 make_hooks(Platform::Windows));
    REQUIRE_FALSE(result.ok);
    REQUIRE(contains(result.output, "not found"));
}

TEST_CASE("icu trim fails when the tools are absent", "[packaging][icu]") {
    test_util::TempDir temp;
    const fs::path dll = make_file(temp.path() / "libicudt78.dll");
    Hooks hooks = make_hooks(Platform::Windows);
    hooks.which = [](const std::string&) { return false; };
    const auto result = packaging::trim_icu_data(dll, hooks);
    REQUIRE_FALSE(result.ok);
    REQUIRE(contains(result.output, "on PATH"));
}