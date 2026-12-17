cmake_minimum_required(VERSION 3.24)
project(cotcher VERSION 1.0.0 LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_AUTOMOC ON)

if(NOT CMAKE_BUILD_TYPE)
  set(CMAKE_BUILD_TYPE Release)
endif()

find_package(Qt6 REQUIRED COMPONENTS Widgets)
find_package(tomlplusplus REQUIRED)

include(FetchContent)
FetchContent_Declare(rapidfuzz-cpp
  GIT_REPOSITORY https://github.com/rapidfuzz/rapidfuzz-cpp.git
  GIT_TAG v3.4.0
  GIT_SHALLOW TRUE
)
FetchContent_MakeAvailable(rapidfuzz-cpp)

# Algorithm layer: no Qt, plain strings and numbers in and out.
add_library(cotcher_core STATIC
  src/text.cpp
  src/encoding.cpp
  src/logging.cpp
  src/paths.cpp
  src/params.cpp
  src/config.cpp
  src/matcher.cpp
  src/controller.cpp
)
target_include_directories(cotcher_core PUBLIC src)
target_link_libraries(cotcher_core PUBLIC tomlplusplus::tomlplusplus rapidfuzz::rapidfuzz)
target_compile_definitions(cotcher_core PRIVATE
  COTCHER_ASSET_DIR="${CMAKE_CURRENT_SOURCE_DIR}/.."
)
if(APPLE)
  target_link_libraries(cotcher_core PRIVATE iconv)
endif()

# GUI shell: Qt Widgets on top of the Qt-free core.
set(COTCHER_APP_SOURCES
  src/main.cpp
  src/main_window.cpp
  src/clipboard_monitor.cpp
  src/flow_layout.cpp
  src/paste.cpp
)
if(WIN32)
  configure_file(win.rc.in ${CMAKE_CURRENT_BINARY_DIR}/win.rc @ONLY)
  list(APPEND COTCHER_APP_SOURCES ${CMAKE_CURRENT_BINARY_DIR}/win.rc)
endif()
add_executable(cotcher WIN32 MACOSX_BUNDLE ${COTCHER_APP_SOURCES})
target_link_libraries(cotcher PRIVATE cotcher_core Qt6::Widgets)
if(WIN32)
  target_link_libraries(cotcher PRIVATE user32)
endif()
if(APPLE)
  set_source_files_properties(${CMAKE_CURRENT_SOURCE_DIR}/../assets/icon.icns
    PROPERTIES MACOSX_PACKAGE_LOCATION Resources)
  target_sources(cotcher PRIVATE ${CMAKE_CURRENT_SOURCE_DIR}/../assets/icon.icns)
  set_target_properties(cotcher PROPERTIES
    MACOSX_BUNDLE_ICON_FILE icon.icns
    MACOSX_BUNDLE_BUNDLE_NAME Cotcher
    MACOSX_BUNDLE_GUI_IDENTIFIER com.cotcher.textmatcher
  )
endif()

include(CTest)
if(BUILD_TESTING)
  find_package(Catch2 3 REQUIRED)
  add_executable(cotcher_tests
    tests/test_smoke.cpp
    tests/test_encoding.cpp
    tests/test_params.cpp
    tests/test_config.cpp
    tests/test_matcher.cpp
    tests/test_controller.cpp
    tests/test_contract.cpp
  )
  target_link_libraries(cotcher_tests PRIVATE
    Catch2::Catch2WithMain cotcher_core
  )
  target_compile_definitions(cotcher_tests PRIVATE
    COTCHER_ASSET_DIR="${CMAKE_CURRENT_SOURCE_DIR}/.."
  )
  include(Catch)
  catch_discover_tests(cotcher_tests)

  # Clipboard suppression state machine needs Qt (QObject/QTimer) but no
  # QApplication; it lives apart from the Qt-free core tests.
  add_executable(cotcher_ui_tests
    tests/test_clipboard.cpp
    src/clipboard_monitor.cpp
  )
  target_link_libraries(cotcher_ui_tests PRIVATE
    Catch2::Catch2WithMain cotcher_core Qt6::Widgets
  )
  catch_discover_tests(cotcher_ui_tests)
endif()