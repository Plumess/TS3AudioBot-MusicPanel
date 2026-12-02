cmake_minimum_required(VERSION 3.16)
project(MusicSeek LANGUAGES CXX)

file(STRINGS "${CMAKE_CURRENT_SOURCE_DIR}/../VERSION" MUSIC_SEEK_VERSION LIMIT_COUNT 1)

set(TS3_PLUGIN_SDK "" CACHE PATH "TeamSpeak 3 Client Plugin SDK API 26 root")
find_path(TS3_SDK_INCLUDE ts3_functions.h HINTS "${TS3_PLUGIN_SDK}/include")
find_path(TS3_SDK_PLUGIN_HEADER plugin.h HINTS "${TS3_PLUGIN_SDK}/src" NO_DEFAULT_PATH)
if(NOT TS3_SDK_INCLUDE OR NOT TS3_SDK_PLUGIN_HEADER)
    message(FATAL_ERROR "Set TS3_PLUGIN_SDK to the extracted TeamSpeak Client Plugin SDK API 26.")
endif()

find_package(Qt5 5.15 REQUIRED COMPONENTS Widgets Network)
add_library(music_seek MODULE seek_plugin.cpp)
target_compile_features(music_seek PRIVATE cxx_std_17)
target_compile_definitions(music_seek PRIVATE MUSIC_SEEK_VERSION="${MUSIC_SEEK_VERSION}")
target_include_directories(music_seek PRIVATE "${TS3_SDK_INCLUDE}" "${TS3_SDK_PLUGIN_HEADER}")
target_link_libraries(music_seek PRIVATE Qt5::Widgets Qt5::Network)
set_target_properties(music_seek PROPERTIES
    CXX_VISIBILITY_PRESET hidden
    VISIBILITY_INLINES_HIDDEN YES
    PREFIX ""
)
if(MSVC)
    set_property(TARGET music_seek PROPERTY MSVC_RUNTIME_LIBRARY "MultiThreaded$<$<CONFIG:Debug>:Debug>")
    target_compile_options(music_seek PRIVATE /utf-8 /W4)
else()
    target_compile_options(music_seek PRIVATE -Wall -Wextra)
endif()
