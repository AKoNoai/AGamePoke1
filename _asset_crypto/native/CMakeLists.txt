cmake_minimum_required(VERSION 3.18.1)
project(pm_asset LANGUAGES C)

option(PMAC_SILENT_LOG "Disable INFO logcat output for release builds" OFF)
option(PMAC_ALLOW_DEV_KEY "Allow compiling with the placeholder DEV sample key" OFF)
set(PMAC_TARGET_LIB "libKRgTbxlWh.so" CACHE STRING "Target engine shared library basename")

add_library(pm_asset SHARED
    src/chacha20_poly1305.c
    src/pmac_container.c
    src/elf_plt_hook.c
    src/pmac_io_hooks.c
    src/pmac_jni.c
)

target_include_directories(pm_asset PRIVATE
    ${CMAKE_CURRENT_SOURCE_DIR}/include
    ${CMAKE_CURRENT_SOURCE_DIR}/src
)

target_compile_features(pm_asset PRIVATE c_std_11)
target_compile_definitions(pm_asset PRIVATE
    PMAC_TARGET_LIB="${PMAC_TARGET_LIB}"
)
if(PMAC_SILENT_LOG)
    target_compile_definitions(pm_asset PRIVATE PMAC_SILENT_LOG=1)
endif()
if(PMAC_ALLOW_DEV_KEY)
    target_compile_definitions(pm_asset PRIVATE PMAC_ALLOW_DEV_KEY=1)
endif()

target_compile_options(pm_asset PRIVATE
    -O2
    -Wall
    -Wextra
    -Werror
    -Wno-unknown-pragmas
    -fvisibility=hidden
    -ffunction-sections
    -fdata-sections
    -fno-omit-frame-pointer
)

target_link_options(pm_asset PRIVATE
    -Wl,--gc-sections
    -Wl,--exclude-libs,ALL
    -Wl,-z,relro
    -Wl,-z,now
    -Wl,-z,noexecstack
    # Compatible with Android 15+ 16 KB page-size devices
    -Wl,-z,max-page-size=16384
)

find_library(LOG_LIB log REQUIRED)
find_library(ANDROID_LIB android REQUIRED)

target_link_libraries(pm_asset PRIVATE
    ${LOG_LIB}
    ${ANDROID_LIB}
    dl
)
