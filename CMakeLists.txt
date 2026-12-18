cmake_minimum_required(VERSION 3.24)
project(cotcher VERSION 1.0.1 LANGUAGES CXX)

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
  src/packaging.cpp
)
target_include_directories(cotcher_core PUBLIC src)
target_link_libraries(cotcher_core PUBLIC tomlplusplus::tomlplusplus rapidfuzz::rapidfuzz)
target_compile_definitions(cotcher_core PRIVATE
  COTCHER_ASSET_DIR="${CMAKE_CURRENT_SOURCE_DIR}"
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
  set_source_files_properties(${CMAKE_CURRENT_SOURCE_DIR}/assets/icon.icns
    PROPERTIES MACOSX_PACKAGE_LOCATION Resources)
  target_sources(cotcher PRIVATE ${CMAKE_CURRENT_SOURCE_DIR}/assets/icon.icns)
  set_target_properties(cotcher PROPERTIES
    MACOSX_BUNDLE_ICON_FILE icon.icns
    MACOSX_BUNDLE_BUNDLE_NAME Cotcher
    MACOSX_BUNDLE_GUI_IDENTIFIER com.cotcher.textmatcher
  )
endif()

# ---- Packaging: CMake/CPack + deployqt ----
# A helper CLI carries the testable packaging logic (env-gated signing, dist
# cleanup, size analysis, icon lookup); CPack and deployqt do the deployment
# and archive generation.
add_executable(cotcher_pack src/pack_main.cpp)
target_link_libraries(cotcher_pack PRIVATE cotcher_core)

set(COTCHER_AUTHOR_SIGNATURE "Yáng Xīnbīn")

install(TARGETS cotcher BUNDLE DESTINATION . RUNTIME DESTINATION .)
if(APPLE)
  # Inside the bundle so dragging cotcher.app to Applications carries its config.
  install(FILES config.toml DESTINATION cotcher.app/Contents/Resources)
  install(DIRECTORY config assets DESTINATION cotcher.app/Contents/Resources)
else()
  install(FILES config.toml DESTINATION .)
  install(DIRECTORY config assets DESTINATION .)
endif()

if(WIN32)
  find_program(WINDEPLOYQT_EXECUTABLE NAMES windeployqt6 windeployqt)
  if(WINDEPLOYQT_EXECUTABLE)
    install(CODE "
      execute_process(
        COMMAND \"${WINDEPLOYQT_EXECUTABLE}\" --release --no-translations \"\${CMAKE_INSTALL_PREFIX}/cotcher.exe\"
        RESULT_VARIABLE deploy_result)
      if(NOT deploy_result EQUAL 0)
        message(FATAL_ERROR \"windeployqt failed (\${deploy_result})\")
      endif()
    ")
  endif()
  # windeployqt bundles Qt's dependencies but not the MinGW compiler runtime
  # the executable itself links; copy it from the toolchain bin directory.
  get_filename_component(COTCHER_COMPILER_BIN "${CMAKE_CXX_COMPILER}" DIRECTORY)
  foreach(runtime_dll libstdc++-6.dll libgcc_s_seh-1.dll libwinpthread-1.dll)
    if(EXISTS "${COTCHER_COMPILER_BIN}/${runtime_dll}")
      install(FILES "${COTCHER_COMPILER_BIN}/${runtime_dll}" DESTINATION .)
    endif()
  endforeach()
  install(CODE "
    file(GLOB ICU_DATA_DLLS \"\${CMAKE_INSTALL_PREFIX}/libicudt*.dll\")
    foreach(icu_dll \${ICU_DATA_DLLS})
      execute_process(
        COMMAND \"$<TARGET_FILE:cotcher_pack>\" trim-icu \"\${icu_dll}\"
        RESULT_VARIABLE trim_result)
      if(NOT trim_result EQUAL 0)
        message(FATAL_ERROR \"ICU data trim failed\")
      endif()
    endforeach()
  ")
  install(CODE "
    execute_process(
      COMMAND \"$<TARGET_FILE:cotcher_pack>\" sign \"\${CMAKE_INSTALL_PREFIX}/cotcher.exe\"
      RESULT_VARIABLE sign_result)
    if(NOT sign_result EQUAL 0)
      message(FATAL_ERROR \"Windows signing failed\")
    endif()
  ")
elseif(APPLE)
  find_program(MACDEPLOYQT_EXECUTABLE NAMES macdeployqt6 macdeployqt)
  if(MACDEPLOYQT_EXECUTABLE)
    install(CODE "
      execute_process(
        COMMAND \"${MACDEPLOYQT_EXECUTABLE}\" \"\${CMAKE_INSTALL_PREFIX}/cotcher.app\"
        RESULT_VARIABLE deploy_result)
      if(NOT deploy_result EQUAL 0)
        message(FATAL_ERROR \"macdeployqt failed (\${deploy_result})\")
      endif()
    ")
  endif()
  install(CODE "
    set(plist \"\${CMAKE_INSTALL_PREFIX}/cotcher.app/Contents/Info.plist\")
    if(EXISTS \"\${plist}\")
      execute_process(COMMAND /usr/libexec/PlistBuddy -c \"Add :CotcherAuthorSignature string ${COTCHER_AUTHOR_SIGNATURE}\" \"\${plist}\" ERROR_QUIET)
      execute_process(COMMAND /usr/libexec/PlistBuddy -c \"Set :CotcherAuthorSignature ${COTCHER_AUTHOR_SIGNATURE}\" \"\${plist}\" ERROR_QUIET)
      execute_process(COMMAND /usr/libexec/PlistBuddy -c \"Add :NSHumanReadableCopyright string © ${COTCHER_AUTHOR_SIGNATURE}\" \"\${plist}\" ERROR_QUIET)
      execute_process(COMMAND /usr/libexec/PlistBuddy -c \"Set :NSHumanReadableCopyright © ${COTCHER_AUTHOR_SIGNATURE}\" \"\${plist}\" ERROR_QUIET)
    endif()
  ")
endif()

install(CODE "
  execute_process(COMMAND \"$<TARGET_FILE:cotcher_pack>\" clean-dist \"\${CMAKE_INSTALL_PREFIX}\")
  execute_process(COMMAND \"$<TARGET_FILE:cotcher_pack>\" analyze \"\${CMAKE_INSTALL_PREFIX}\")
")

set(CPACK_PACKAGE_NAME "cotcher")
set(CPACK_PACKAGE_VERSION_MAJOR ${PROJECT_VERSION_MAJOR})
set(CPACK_PACKAGE_VERSION_MINOR ${PROJECT_VERSION_MINOR})
set(CPACK_PACKAGE_VERSION_PATCH ${PROJECT_VERSION_PATCH})
set(CPACK_PACKAGE_DESCRIPTION_SUMMARY "A clipboard-driven text matching tool")
set(CPACK_PACKAGE_DIRECTORY "${CMAKE_BINARY_DIR}/dist")
if(WIN32)
  set(CPACK_GENERATOR "ZIP")
  set(CPACK_PACKAGE_FILE_NAME "cotcher-windows")
elseif(APPLE)
  set(CPACK_GENERATOR "DragNDrop")
  set(CPACK_PACKAGE_FILE_NAME "cotcher-macos")
  set(CPACK_DMG_VOLUME_NAME "Cotcher")
else()
  set(CPACK_GENERATOR "TGZ")
  set(CPACK_PACKAGE_FILE_NAME "cotcher-linux")
endif()
include(CPack)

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
    tests/test_packaging.cpp
  )
  target_link_libraries(cotcher_tests PRIVATE
    Catch2::Catch2WithMain cotcher_core
  )
  target_compile_definitions(cotcher_tests PRIVATE
    COTCHER_ASSET_DIR="${CMAKE_CURRENT_SOURCE_DIR}"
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

  # Regenerate the matcher regression golden from the C++ TextMatcher.
  add_executable(gen_contract_fixtures src/gen_contract_fixtures.cpp)
  target_link_libraries(gen_contract_fixtures PRIVATE cotcher_core)
  target_compile_definitions(gen_contract_fixtures PRIVATE
    COTCHER_ASSET_DIR="${CMAKE_CURRENT_SOURCE_DIR}"
  )
endif()