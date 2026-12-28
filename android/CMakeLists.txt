# SPDX-License-Identifier: GPL-3.0-or-later
cmake_minimum_required(VERSION 3.22)
project(DevilInput LANGUAGES CXX)
set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_POSITION_INDEPENDENT_CODE ON)
set(CMAKE_CXX_VISIBILITY_PRESET hidden)
set(CMAKE_VISIBILITY_INLINES_HIDDEN YES)
set(ROOT "${CMAKE_CURRENT_SOURCE_DIR}/..")
find_package(Python3 REQUIRED COMPONENTS Interpreter)
foreach(name IN ITEMS phrase topic)
    add_custom_command(OUTPUT ${name}.inc
        COMMAND "${Python3_EXECUTABLE}" -IB "${ROOT}/core/${name}build.py" "${CMAKE_CURRENT_BINARY_DIR}/${name}.inc"
        DEPENDS "${ROOT}/core/${name}build.py" "${ROOT}/noisy.json" "${ROOT}/discourse.json" "${ROOT}/syllables.json"
        VERBATIM)
endforeach()
add_library(engine OBJECT
    ${ROOT}/core/decoder.cpp
    ${ROOT}/neural/decode.cc ${ROOT}/neural/context.cc ${ROOT}/neural/noisy.cc
    ${ROOT}/neural/spelling.cc ${ROOT}/neural/discourse.cc ${ROOT}/neural/ngram.cc
    phrase.inc topic.inc)
target_include_directories(engine PRIVATE "${CMAKE_CURRENT_BINARY_DIR}")
target_compile_options(engine PRIVATE -fno-math-errno -fno-signed-zeros -fno-trapping-math -fassociative-math)
add_library(devil SHARED native/jni.cpp native/t9.cpp)
target_link_libraries(devil PRIVATE engine)
if(ANDROID)
    target_link_options(devil PRIVATE -Wl,-z,max-page-size=16384,-z,relro,-z,now,--gc-sections,--exclude-libs,ALL,-s)
else()
    # The Studio runtime may omit JDK development headers. Use the same
    # self-contained JNI interface as the actual Android build.
    configure_file("${NDK_JNI_HEADER}" "${CMAKE_CURRENT_BINARY_DIR}/jni.h" COPYONLY)
    target_include_directories(devil PRIVATE "${CMAKE_CURRENT_BINARY_DIR}")
    target_link_libraries(devil PRIVATE pthread)
endif()
if(NOT ANDROID)
    add_executable(native_tests native/t9.cpp native/t9_test.cpp)
    target_compile_options(native_tests PRIVATE -UNDEBUG)
    target_link_libraries(native_tests PRIVATE engine pthread)
endif()
