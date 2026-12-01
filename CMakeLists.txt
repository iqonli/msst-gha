cmake_minimum_required(VERSION 3.17)
project(MSSTActions VERSION 0.1.0 LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_POSITION_INDEPENDENT_CODE ON)

set(GGML_CUDA OFF CACHE BOOL "No GPU in GitHub Actions" FORCE)
set(GGML_VULKAN OFF CACHE BOOL "No GPU in GitHub Actions" FORCE)
set(GGML_METAL OFF CACHE BOOL "No GPU in GitHub Actions" FORCE)
set(GGML_NATIVE OFF CACHE BOOL "Portable baseline x86_64 build" FORCE)
set(BSR_BUILD_CLI OFF CACHE BOOL "Use MSST-Actions CLI" FORCE)
set(BSR_BUILD_TESTS OFF CACHE BOOL "Standalone tests only" FORCE)
set(BUILD_SHARED_LIBS OFF CACHE BOOL "Prefer self-contained binaries" FORCE)

if(NOT EXISTS "${CMAKE_CURRENT_SOURCE_DIR}/vendor/bsroformer/CMakeLists.txt")
    message(FATAL_ERROR "Missing vendor/bsroformer. Run bash tools/bootstrap.sh first.")
endif()
if(NOT EXISTS "${CMAKE_CURRENT_SOURCE_DIR}/vendor/ggml/CMakeLists.txt")
    message(FATAL_ERROR "Missing vendor/ggml. Run bash tools/bootstrap.sh first.")
endif()

set(GGML_DIR "${CMAKE_CURRENT_SOURCE_DIR}/vendor/ggml" CACHE PATH "Pinned GGML checkout" FORCE)
add_subdirectory(vendor/bsroformer)

add_executable(msst-cpu
    src/main.cpp
    vendor/bsroformer/src/audio.cpp
)
target_link_libraries(msst-cpu PRIVATE bs_roformer)
target_include_directories(msst-cpu PRIVATE
    "${CMAKE_CURRENT_SOURCE_DIR}/vendor/bsroformer/include"
    "${CMAKE_CURRENT_SOURCE_DIR}/vendor/bsroformer/third_party"
)
if(MSVC)
    target_compile_options(msst-cpu PRIVATE /W3 /utf-8)
else()
    target_compile_options(msst-cpu PRIVATE -Wall -Wextra -Wpedantic)
endif()

include(CTest)
if(BUILD_TESTING)
    add_test(NAME cli_help COMMAND msst-cpu --help)
    add_test(NAME cli_invalid_args COMMAND msst-cpu)
    set_tests_properties(cli_invalid_args PROPERTIES WILL_FAIL TRUE)
endif()
