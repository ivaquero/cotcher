#include "packaging.hpp"

#include <algorithm>
#include <cctype>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <iterator>
#include <set>
#include <sstream>

#ifdef _WIN32
#include <windows.h>
#else
#include <sys/wait.h>
#endif

namespace packaging {
namespace {

std::string trim(const std::string& s) {
    std::size_t b = 0;
    std::size_t e = s.size();
    while (b < e && std::isspace(static_cast<unsigned char>(s[b]))) {
        ++b;
    }
    while (e > b && std::isspace(static_cast<unsigned char>(s[e - 1]))) {
        --e;
    }
    return s.substr(b, e - b);
}

std::string lower(std::string s) {
    for (auto& c : s) {
        c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
    }
    return s;
}

std::string mb(std::uintmax_t bytes) {
    char buf[64];
    std::snprintf(buf, sizeof(buf), "%.1f", static_cast<double>(bytes) / (1024.0 * 1024.0));
    return buf;
}

std::string real_getenv(const std::string& name) {
    const char* value = std::getenv(name.c_str());
    return value ? value : "";
}

bool real_which(const std::string& tool) {
    const std::string path_var = real_getenv("PATH");
#ifdef _WIN32
    const char sep = ';';
#else
    const char sep = ':';
#endif
    std::stringstream ss(path_var);
    std::string dir;
    while (std::getline(ss, dir, sep)) {
        if (dir.empty()) {
            continue;
        }
        const fs::path candidate = fs::path(dir) / tool;
        std::error_code ec;
        if (fs::is_regular_file(candidate, ec)) {
            return true;
        }
#ifdef _WIN32
        if (fs::is_regular_file(fs::path(dir) / (tool + ".exe"), ec)) {
            return true;
        }
#endif
    }
    return false;
}

bool real_remove(const fs::path& p, std::string& err) {
    std::error_code ec;
    if (fs::is_directory(p, ec)) {
        fs::remove_all(p, ec);
    } else {
        fs::remove(p, ec);
    }
    if (ec) {
        err = ec.message();
        return false;
    }
    return true;
}

std::string quote_arg(const std::string& arg) {
    std::string out = "\"";
    for (char c : arg) {
        if (c == '"') {
            out += '\\';
        }
        out += c;
    }
    out += "\"";
    return out;
}

// cmd.exe mis-parses a command line whose first token is quoted, so only quote
// arguments that actually need it (whitespace or shell metacharacters).
bool needs_quotes(const std::string& arg) {
    return arg.empty() || arg.find_first_of(" \t\"&|<>^") != std::string::npos;
}

CommandResult real_run(const std::vector<std::string>& cmd) {
    std::string shell_cmd;
    for (const auto& arg : cmd) {
        if (!shell_cmd.empty()) {
            shell_cmd += ' ';
        }
        shell_cmd += needs_quotes(arg) ? quote_arg(arg) : arg;
    }
    shell_cmd += " 2>&1";
#ifdef _WIN32
    FILE* pipe = _popen(shell_cmd.c_str(), "r");
#else
    FILE* pipe = popen(shell_cmd.c_str(), "r");
#endif
    if (!pipe) {
        return {false, ""};
    }
    std::string out;
    char buf[4096];
    std::size_t n;
    while ((n = std::fread(buf, 1, sizeof(buf), pipe)) > 0) {
        out.append(buf, n);
    }
#ifdef _WIN32
    const int status = _pclose(pipe);
    const bool ok = status == 0;
#else
    const int status = pclose(pipe);
    const bool ok = WIFEXITED(status) && WEXITSTATUS(status) == 0;
#endif
    return {ok, out};
}

bool ends_with(const std::string& s, const std::string& suffix) {
    return s.size() >= suffix.size() && s.compare(s.size() - suffix.size(), suffix.size(), suffix) == 0;
}

bool matches_leftover(const fs::path& p) {
    const std::string name = p.filename().string();
    if (name == "__pycache__") {
        return true;
    }
    return ends_with(name, ".dist-info") || ends_with(name, ".egg-info") ||
           ends_with(name, ".dSYM") || ends_with(name, ".pdb") || ends_with(name, ".pyc") ||
           ends_with(name, ".pyo");
}

}  // namespace

Platform current_platform() {
#ifdef _WIN32
    return Platform::Windows;
#elif defined(__APPLE__)
    return Platform::MacOS;
#elif defined(__linux__)
    return Platform::Linux;
#else
    return Platform::Other;
#endif
}

Hooks default_hooks() {
    Hooks hooks;
    hooks.getenv = real_getenv;
    hooks.which = real_which;
    hooks.remove = real_remove;
    hooks.run = real_run;
    return hooks;
}

bool env_flag_enabled(const std::string& name, const Hooks& hooks) {
    const std::string value = lower(trim(hooks.getenv(name)));
    return value == "1" || value == "true" || value == "yes" || value == "on";
}

bool is_dist_cleanup_enabled(const Hooks& hooks) {
    return env_flag_enabled(DIST_CLEAN_ENV, hooks);
}

bool is_windows_sign_enabled(const Hooks& hooks) {
    return env_flag_enabled(WINDOWS_SIGN_ENV, hooks);
}

std::vector<fs::path> collect_leftovers(const fs::path& dist) {
    std::vector<fs::path> targets;
    std::error_code ec;
    if (!fs::exists(dist, ec)) {
        return targets;
    }
    for (const auto& entry : fs::recursive_directory_iterator(dist, ec)) {
        if (matches_leftover(entry.path())) {
            targets.push_back(entry.path());
        }
    }
    return targets;
}

std::string clean_build_files(const fs::path& root, const Hooks& hooks) {
    std::string out;
    for (const char* name : {"build", "dist", "__pycache__"}) {
        const fs::path target = root / name;
        std::error_code ec;
        if (fs::exists(target, ec)) {
            std::string err;
            hooks.remove(target, err);
            out += std::string("Deleted: ") + name + "\n";
        }
    }
    return out;
}

std::string clean_unnecessary_files(const fs::path& dist, const Hooks& hooks) {
    std::error_code ec;
    if (!fs::exists(dist, ec)) {
        return "";
    }
    const std::vector<fs::path> targets = collect_leftovers(dist);
    if (targets.empty()) {
        return "";
    }
    std::string out;
    if (!is_dist_cleanup_enabled(hooks)) {
        out += "Found " + std::to_string(targets.size()) + " unnecessary files in dist (report only)\n";
        for (const auto& path : targets) {
            out += "  would remove: " + path.string() + "\n";
        }
        out += std::string("Set ") + DIST_CLEAN_ENV + "=1 to remove them\n";
        return out;
    }
    std::size_t removed_count = 0;
    std::uintmax_t total_size_removed = 0;
    for (const auto& path : targets) {
        std::error_code sec;
        if (fs::is_regular_file(path, sec)) {
            total_size_removed += fs::file_size(path, sec);
        } else if (fs::is_directory(path, sec)) {
            for (const auto& child : fs::recursive_directory_iterator(path, sec)) {
                if (child.is_regular_file()) {
                    total_size_removed += child.file_size();
                }
            }
        }
        std::string err;
        if (hooks.remove(path, err)) {
            ++removed_count;
        } else {
            out += "Warning: could not remove " + path.string() + ": " + err + "\n";
        }
    }
    if (removed_count > 0) {
        out += "Removed " + std::to_string(removed_count) + " unnecessary files (" +
               mb(total_size_removed) + " MB) from dist\n";
    }
    return out;
}

std::string analyze_dist_size(const fs::path& dist) {
    std::error_code ec;
    if (!fs::exists(dist, ec)) {
        return "";
    }
    std::vector<std::pair<fs::path, std::uintmax_t>> file_sizes;
    for (const auto& entry : fs::recursive_directory_iterator(dist, ec)) {
        if (entry.is_regular_file()) {
            file_sizes.emplace_back(entry.path(), entry.file_size());
        }
    }
    std::sort(file_sizes.begin(), file_sizes.end(),
              [](const auto& a, const auto& b) { return a.second > b.second; });
    std::uintmax_t total = 0;
    for (const auto& [_, size] : file_sizes) {
        total += size;
    }
    std::string out = "\nAnalyzing dist directory size...\n";
    out += "Total dist size: " + mb(total) + " MB\n";
    out += "\nLargest files:\n";
    const std::size_t top = std::min<std::size_t>(file_sizes.size(), 10);
    for (std::size_t i = 0; i < top; ++i) {
        char line[1024];
        const std::string rel = file_sizes[i].first.lexically_relative(dist).generic_string();
        std::snprintf(line, sizeof(line), "%2zu. %s - %s MB\n", i + 1, rel.c_str(),
                      mb(file_sizes[i].second).c_str());
        out += line;
    }
    out += "\nOptimization suggestions:\n";
    const std::vector<std::string> libraries = {"numpy", "scipy",    "pandas",
                                                "matplotlib", "tensorflow", "torch"};
    bool scientific = false;
    for (const auto& [path, size] : file_sizes) {
        if (size > 5 * 1024 * 1024) {
            const std::string text = path.string();
            for (const auto& lib : libraries) {
                if (text.find(lib) != std::string::npos) {
                    scientific = true;
                }
            }
        }
    }
    if (scientific) {
        out += "- Consider excluding large scientific libraries if not needed\n";
    }
    std::size_t debug_count = 0;
    for (const auto& [path, _] : file_sizes) {
        const std::string text = path.string();
        if (ends_with(text, ".pdb") || ends_with(text, ".dSYM")) {
            ++debug_count;
        }
    }
    if (debug_count > 0) {
        out += "- Found " + std::to_string(debug_count) + " debug symbol files that can be removed\n";
    }
    const std::vector<std::string> dirs = {"__pycache__", "test", "tests", "doc", "docs",
                                           "example", "examples", "demo", "demos"};
    std::size_t unnecessary = 0;
    for (const auto& [path, _] : file_sizes) {
        const std::string name = path.filename().string();
        const std::string lname = lower(name);
        bool flagged = ends_with(lname, ".pyc") || ends_with(lname, ".pyo");
        if (!flagged) {
            for (const auto& part : path) {
                const std::string lpart = lower(part.string());
                if (std::find(dirs.begin(), dirs.end(), lpart) != dirs.end()) {
                    flagged = true;
                    break;
                }
            }
        }
        if (flagged) {
            ++unnecessary;
        }
    }
    if (unnecessary > 0) {
        out += "- Found " + std::to_string(unnecessary) + " potentially unnecessary files\n";
    }
    return out;
}

IconResult prepare_windows_icon_ico(const fs::path& ico_path, const Hooks& hooks) {
    if (hooks.platform != Platform::Windows) {
        return {"", ""};
    }
    std::error_code ec;
    if (fs::exists(ico_path, ec)) {
        return {ico_path.string(), ""};
    }
    return {"", "Warning: " + ico_path.string() + " not found. Using default Windows icon.\n"};
}

IconResult prepare_macos_icon_icns(const fs::path& svg_path, const fs::path& icns_path,
                                   const Hooks& hooks) {
    if (hooks.platform != Platform::MacOS) {
        return {"", ""};
    }
    std::error_code ec;
    const bool svg_exists = fs::exists(svg_path, ec);
    if (!svg_exists && fs::exists(icns_path, ec)) {
        return {icns_path.string(), ""};
    }
    if (!svg_exists) {
        return {"", "Warning: " + svg_path.string() + " not found. Using default macOS icon.\n"};
    }
    std::vector<std::string> missing;
    for (const char* tool : {"rsvg-convert", "iconutil"}) {
        if (!hooks.which(tool)) {
            missing.emplace_back(tool);
        }
    }
    if (!missing.empty()) {
        std::string joined;
        for (std::size_t i = 0; i < missing.size(); ++i) {
            if (i) {
                joined += ", ";
            }
            joined += missing[i];
        }
        return {"", "Warning: missing tools for macOS icon generation (" + joined +
                        "). Using default macOS icon.\n"};
    }
    const fs::path iconset = fs::path("build") / "icon.iconset";
    fs::remove_all(iconset, ec);
    fs::create_directories(iconset, ec);
    for (int n : {16, 32, 128, 256, 512}) {
        for (int scale : {1, 2}) {
            const std::string suffix = scale == 2 ? "@2x" : "";
            const std::string filename =
                "icon_" + std::to_string(n) + "x" + std::to_string(n) + suffix + ".png";
            const std::string px = std::to_string(n * scale);
            const std::vector<std::string> args = {"rsvg-convert", "-w", px, "-h", px,
                                                   svg_path.string(), "-o", (iconset / filename).string()};
            if (!hooks.run(args).ok) {
                return {"", "Warning: failed to render macOS icon PNG. Using default macOS icon.\n"};
            }
        }
    }
    const std::vector<std::string> iconutil = {"iconutil", "-c", "icns", iconset.string(), "-o",
                                               icns_path.string()};
    if (!hooks.run(iconutil).ok) {
        return {"", "Warning: failed to build .icns icon. Using default macOS icon.\n"};
    }
    return {icns_path.string(), "Prepared macOS app icon: " + icns_path.string() + "\n"};
}

SignResult sign_windows_executable(const fs::path& exe_path, const Hooks& hooks) {
    if (hooks.platform != Platform::Windows) {
        return {true, ""};
    }
    if (!is_windows_sign_enabled(hooks)) {
        return {true, std::string("Skipping Windows code signing (set ") + WINDOWS_SIGN_ENV +
                          "=1 to enable).\n"};
    }
    std::error_code ec;
    if (!fs::exists(exe_path, ec)) {
        return {false, "Error: executable to sign not found: " + exe_path.string() + "\n"};
    }
    std::string signtool = trim(hooks.getenv(SIGNTOOL_ENV));
    if (signtool.empty()) {
        signtool = "signtool";
    }
    const std::string cert_file = trim(hooks.getenv(CERT_FILE_ENV));
    const std::string cert_sha1 = trim(hooks.getenv(CERT_SHA1_ENV));
    const std::string cert_password = hooks.getenv(CERT_PASSWORD_ENV);
    std::string timestamp_url = trim(hooks.getenv(TIMESTAMP_URL_ENV));
    if (timestamp_url.empty()) {
        timestamp_url = DEFAULT_TIMESTAMP_URL;
    }
    if (cert_file.empty() && cert_sha1.empty()) {
        return {false, std::string("Error: signing enabled but no certificate provided. Set ") +
                           CERT_FILE_ENV + " or " + CERT_SHA1_ENV + ".\n"};
    }
    std::vector<std::string> cmd = {signtool, "sign", "/fd", "SHA256", "/td", "SHA256"};
    if (!cert_file.empty()) {
        cmd.push_back("/f");
        cmd.push_back(cert_file);
        if (!cert_password.empty()) {
            cmd.push_back("/p");
            cmd.push_back(cert_password);
        }
    } else {
        cmd.push_back("/sha1");
        cmd.push_back(cert_sha1);
    }
    if (!timestamp_url.empty()) {
        cmd.push_back("/tr");
        cmd.push_back(timestamp_url);
    }
    cmd.push_back(exe_path.string());

    std::string out = "Signing Windows executable: " + exe_path.string() + "\n";
    const CommandResult result = hooks.run(cmd);
    if (!result.ok) {
        return {false, out + "Windows signing failed:\n" + result.output};
    }
    return {true, out + "Windows executable signed successfully.\n"};
}

namespace {

std::uint16_t rd16(const std::vector<std::uint8_t>& b, std::size_t off) {
    return static_cast<std::uint16_t>(b[off]) | (static_cast<std::uint16_t>(b[off + 1]) << 8);
}

std::uint32_t rd32(const std::vector<std::uint8_t>& b, std::size_t off) {
    return static_cast<std::uint32_t>(b[off]) | (static_cast<std::uint32_t>(b[off + 1]) << 8) |
           (static_cast<std::uint32_t>(b[off + 2]) << 16) |
           (static_cast<std::uint32_t>(b[off + 3]) << 24);
}

bool icu_magic_at(const std::vector<std::uint8_t>& b, std::size_t i) {
    return b[i + 2] == 0xda && b[i + 3] == 0x27 && b[i + 12] == 'C' && b[i + 13] == 'm' &&
           b[i + 14] == 'n' && b[i + 15] == 'D';
}

const std::set<std::string>& icu_global_tables() {
    static const std::set<std::string> tables = {
        "currencyNumericCodes", "dayPeriods",      "genderList",    "grammaticalFeatures",
        "icustd",               "icuver",          "keyTypeData",   "langInfo",
        "metaZones",            "metadata",        "numberingSystems", "pluralRanges",
        "plurals",              "pool",            "res_index",     "supplementalData",
        "timezoneTypes",        "units",           "windowsZones",  "zoneinfo64"};
    return tables;
}

std::string item_stem(const std::string& item) {
    const auto slash = item.rfind('/');
    const std::string base = slash == std::string::npos ? item : item.substr(slash + 1);
    return ends_with(base, ".res") ? base.substr(0, base.size() - 4) : base;
}

}  // namespace

std::vector<std::uint8_t> carve_icu_package(const std::vector<std::uint8_t>& image) {
    const std::size_t n = image.size();
    if (n < 0x40) {
        return {};
    }
    const std::size_t nt = rd32(image, 0x3c);
    if (nt + 24 > n || image[nt] != 'P' || image[nt + 1] != 'E' || image[nt + 2] != 0 ||
        image[nt + 3] != 0) {
        return {};
    }
    const std::uint16_t num_sections = rd16(image, nt + 6);
    const std::uint16_t opt_size = rd16(image, nt + 20);
    const std::size_t sec = nt + 24 + opt_size;
    if (sec + static_cast<std::size_t>(num_sections) * 40 > n) {
        return {};
    }
    for (std::uint16_t s = 0; s < num_sections; ++s) {
        const std::size_t h = sec + static_cast<std::size_t>(s) * 40;
        const std::uint32_t raw_size = rd32(image, h + 16);
        const std::uint32_t raw_ptr = rd32(image, h + 20);
        const std::size_t begin = raw_ptr;
        const std::size_t end = static_cast<std::size_t>(raw_ptr) + raw_size;
        if (end > n || raw_size < 16) {
            continue;
        }
        for (std::size_t i = begin; i + 16 <= end; ++i) {
            if (icu_magic_at(image, i)) {
                return std::vector<std::uint8_t>(image.begin() + begin, image.begin() + end);
            }
        }
    }
    return {};
}

bool icu_item_kept(const std::string& item) {
    if (item.rfind("brkitr/", 0) == 0) {
        return true;
    }
    if (ends_with(item, ".icu") || ends_with(item, ".nrm") || ends_with(item, ".cfu")) {
        return true;
    }
    if (ends_with(item, ".cnv") || ends_with(item, ".spp")) {
        return false;
    }
    if (item.rfind("translit/", 0) == 0) {
        return false;
    }
    if (!ends_with(item, ".res")) {
        return false;
    }
    const std::string stem = item_stem(item);
    if (stem == "res_index" || stem == "pool") {
        return true;
    }
    if (item.find('/') == std::string::npos && icu_global_tables().count(stem)) {
        return true;
    }
    if (stem == "root") {
        return true;
    }
    const std::string lang = stem.substr(0, stem.find('_'));
    return lang == "en" || lang == "zh";
}

std::vector<std::string> icu_items_to_remove(const std::vector<std::string>& items) {
    std::vector<std::string> remove;
    for (const auto& item : items) {
        if (!icu_item_kept(item)) {
            remove.push_back(item);
        }
    }
    return remove;
}

IcuTrimResult trim_icu_data(const fs::path& dll_path, const Hooks& hooks) {
    if (hooks.platform != Platform::Windows) {
        return {true, ""};
    }
    std::error_code ec;
    if (!fs::is_regular_file(dll_path, ec)) {
        return {false, "Error: ICU data DLL not found: " + dll_path.string() + "\n"};
    }
    for (const char* tool : {"icupkg", "genccode", "gcc"}) {
        if (!hooks.which(tool)) {
            return {false, std::string("Error: ICU trim requires ") + tool + " on PATH.\n"};
        }
    }

    std::ifstream in(dll_path, std::ios::binary);
    const std::vector<std::uint8_t> image((std::istreambuf_iterator<char>(in)),
                                          std::istreambuf_iterator<char>());
    const auto package = carve_icu_package(image);
    if (package.empty()) {
        return {false, "Error: no ICU data package found in " + dll_path.string() + "\n"};
    }

    std::string name = dll_path.filename().string();
    if (name.rfind("lib", 0) == 0) {
        name = name.substr(3);
    }
    if (ends_with(name, ".dll")) {
        name = name.substr(0, name.size() - 4);
    }

    const fs::path work = dll_path.parent_path() / ".icu-trim";
    fs::remove_all(work, ec);
    fs::create_directories(work, ec);
    const auto cleanup = [&] { fs::remove_all(work, ec); };

    // icupkg infers the package prefix from the input filename; the internal
    // items are prefixed "<name>l/" (little-endian/ASCII), so name it to match.
    const fs::path dat = work / (name + "l.dat");
    {
        std::ofstream o(dat, std::ios::binary);
        o.write(reinterpret_cast<const char*>(package.data()),
                static_cast<std::streamsize>(package.size()));
    }

    const auto listed = hooks.run({"icupkg", "-l", dat.string()});
    if (!listed.ok) {
        cleanup();
        return {false, "Error: icupkg -l failed:\n" + listed.output};
    }
    std::vector<std::string> items;
    std::stringstream ss(listed.output);
    std::string line;
    while (std::getline(ss, line)) {
        line = trim(line);
        if (!line.empty() && line.find(' ') == std::string::npos &&
            line.find('.') != std::string::npos) {
            items.push_back(line);
        }
    }
    const auto remove = icu_items_to_remove(items);
    if (remove.empty()) {
        cleanup();
        return {true, "ICU data already minimal; nothing to trim.\n"};
    }
    const fs::path remove_txt = work / "remove.txt";
    {
        std::ofstream o(remove_txt);
        for (const auto& it : remove) {
            o << it << "\n";
        }
    }

    const fs::path trimmed = work / "trimmed.dat";
    const auto trimmed_res = hooks.run({"icupkg", "-r", remove_txt.string(), "--ignore-deps", "-tl",
                                        dat.string(), trimmed.string()});
    if (!trimmed_res.ok || !fs::exists(trimmed, ec)) {
        cleanup();
        return {false, "Error: icupkg trim failed:\n" + trimmed_res.output};
    }

    const auto gen = hooks.run({"genccode", "-d", work.string(), "-n", name, "-e", name,
                                trimmed.string()});
    if (!gen.ok) {
        cleanup();
        return {false, "Error: genccode failed:\n" + gen.output};
    }
    fs::path cfile;
    for (const auto& entry : fs::directory_iterator(work, ec)) {
        if (ends_with(entry.path().filename().string(), "_dat.c")) {
            cfile = entry.path();
        }
    }
    if (cfile.empty()) {
        cleanup();
        return {false, "Error: genccode produced no C array.\n"};
    }

    const fs::path def = work / (name + ".def");
    {
        std::ofstream o(def);
        o << "EXPORTS\n    " << name << "_dat\n";
    }
    const fs::path out_dll = work / ("lib" + name + ".dll");
    const fs::path implib = work / ("lib" + name + ".dll.a");
    const auto cc = hooks.run({"gcc", "-shared", "-O0", cfile.string(), def.string(), "-o",
                               out_dll.string(), "-Wl,--out-implib," + implib.string()});
    if (!cc.ok || !fs::exists(out_dll, ec)) {
        cleanup();
        return {false, "Error: gcc link failed:\n" + cc.output};
    }

    const auto old_size = fs::file_size(dll_path, ec);
    fs::copy_file(out_dll, dll_path, fs::copy_options::overwrite_existing, ec);
    if (ec) {
        cleanup();
        return {false, "Error: could not replace " + dll_path.string() + ": " + ec.message() + "\n"};
    }
    const auto new_size = fs::file_size(dll_path, ec);
    cleanup();
    return {true, "Trimmed ICU data " + dll_path.filename().string() + ": " + mb(old_size) +
                      " -> " + mb(new_size) + " MB (" + std::to_string(remove.size()) +
                      " items removed)\n"};
}

}  // namespace packaging