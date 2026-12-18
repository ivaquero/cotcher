// Packaging helper invoked by the CMake/CPack flow: env-gated signing, dist
// cleanup, size analysis and ICU trimming. The heavy lifting (Qt runtime
// deployment, archive generation) stays with windeployqt/macdeployqt and CPack.

#include <cstdio>
#include <string>

#include "packaging.hpp"

int main(int argc, char* argv[]) {
    if (argc < 2) {
        std::fprintf(stderr,
                     "usage: cotcher_pack <clean-dist|analyze|sign|trim-icu> ...\n");
        return 2;
    }
    const std::string command = argv[1];
    if (command == "clean-dist" && argc >= 3) {
        std::printf("%s", packaging::clean_unnecessary_files(argv[2]).c_str());
        return 0;
    }
    if (command == "analyze" && argc >= 3) {
        std::printf("%s", packaging::analyze_dist_size(argv[2]).c_str());
        return 0;
    }
    if (command == "sign" && argc >= 3) {
        const auto result = packaging::sign_windows_executable(argv[2]);
        std::printf("%s", result.output.c_str());
        return result.ok ? 0 : 1;
    }
    if (command == "trim-icu" && argc >= 3) {
        const auto result = packaging::trim_icu_data(argv[2]);
        std::printf("%s", result.output.c_str());
        return result.ok ? 0 : 1;
    }
    std::fprintf(stderr, "unknown or incomplete command: %s\n", command.c_str());
    return 2;
}