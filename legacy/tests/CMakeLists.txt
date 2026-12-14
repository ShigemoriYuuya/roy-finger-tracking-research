# File: tests/CMakeLists.txt
# PINKY_WIP: unit tests of the pinky assist (header-only code in driver/src and shared/).
# Standalone so the driver's CMakeLists.txt stays unchanged. It reuses the headers the driver build downloads
# (openvr_driver.h, nlohmann/json.hpp): configure the driver once first, or set ROY_THIRD_PARTY_INC.
#   cmake -S tests -B tests/build -A x64
#   cmake --build tests/build --config Release
#   ctest --test-dir tests/build -C Release --output-on-failure
cmake_minimum_required(VERSION 3.20)
project(pinky_assist_tests LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

set(ROY_THIRD_PARTY_INC "${CMAKE_SOURCE_DIR}/../driver/build/third_party/include"
    CACHE PATH "Folder with openvr_driver.h and nlohmann/json.hpp")
if(NOT EXISTS "${ROY_THIRD_PARTY_INC}/openvr_driver.h" OR NOT EXISTS "${ROY_THIRD_PARTY_INC}/nlohmann/json.hpp")
    message(FATAL_ERROR "openvr_driver.h / nlohmann/json.hpp not found in ${ROY_THIRD_PARTY_INC}. "
                        "Configure the driver first (cmake -S driver -B driver/build) or set ROY_THIRD_PARTY_INC.")
endif()

add_executable(pinky_assist_tests pinky_assist_tests.cpp)
# Third-party headers as system headers, so /W4 reports only our own code
target_include_directories(pinky_assist_tests SYSTEM PRIVATE "${ROY_THIRD_PARTY_INC}")
target_include_directories(pinky_assist_tests PRIVATE
    "${CMAKE_SOURCE_DIR}/../shared"
    "${CMAKE_SOURCE_DIR}/../driver/src"
)
target_compile_definitions(pinky_assist_tests PRIVATE
    PINKY_LAYOUT_FILE="${CMAKE_SOURCE_DIR}/pinky_layout.txt")
if(MSVC)
    target_compile_options(pinky_assist_tests PRIVATE /utf-8 /W4 /permissive- /external:W0)
else()
    target_compile_options(pinky_assist_tests PRIVATE -Wall -Wextra)
endif()

enable_testing()
add_test(NAME pinky_assist_tests COMMAND pinky_assist_tests)
