cmake_minimum_required(VERSION 3.20)
project(s600_control_link VERSION 0.1.0 LANGUAGES CXX)

option(S600_ENABLE_SANITIZERS "Enable AddressSanitizer and UndefinedBehaviorSanitizer" OFF)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

find_package(Threads REQUIRED)

set(S600_LOCAL_OPENSSL "${CMAKE_CURRENT_SOURCE_DIR}/.deps/openssl/usr")
if(EXISTS "${S600_LOCAL_OPENSSL}/include/openssl/ssl.h")
  find_path(OPENSSL_INCLUDE_DIR openssl/ssl.h
            PATHS "${S600_LOCAL_OPENSSL}/include" NO_DEFAULT_PATH)
  find_path(S600_OPENSSL_PLATFORM_INCLUDE openssl/opensslconf.h
            PATHS "${S600_LOCAL_OPENSSL}/include/${CMAKE_LIBRARY_ARCHITECTURE}"
            NO_DEFAULT_PATH)
  find_library(OPENSSL_SSL_LIBRARY ssl
               PATHS "${S600_LOCAL_OPENSSL}/lib/${CMAKE_LIBRARY_ARCHITECTURE}"
               NO_DEFAULT_PATH)
  find_library(OPENSSL_CRYPTO_LIBRARY crypto
               PATHS "${S600_LOCAL_OPENSSL}/lib/${CMAKE_LIBRARY_ARCHITECTURE}"
               NO_DEFAULT_PATH)
  set(CMAKE_BUILD_RPATH "${S600_LOCAL_OPENSSL}/lib/${CMAKE_LIBRARY_ARCHITECTURE}")
endif()
find_package(OpenSSL REQUIRED)

add_library(s600_core
  src/actuator_sink.cpp
  src/client.cpp
  src/lease_manager.cpp
  src/protocol.cpp
  src/tls.cpp
)
target_include_directories(s600_core PUBLIC include src)
if(S600_OPENSSL_PLATFORM_INCLUDE)
  target_include_directories(s600_core PUBLIC "${S600_OPENSSL_PLATFORM_INCLUDE}")
endif()
target_link_libraries(s600_core PUBLIC Threads::Threads OpenSSL::SSL OpenSSL::Crypto)
target_compile_options(s600_core PRIVATE -Wall -Wextra -Wpedantic -Werror)

add_executable(s600_server src/server.cpp src/server_main.cpp)
target_link_libraries(s600_server PRIVATE s600_core)
target_compile_options(s600_server PRIVATE -Wall -Wextra -Wpedantic -Werror)

add_executable(s600_client src/client_main.cpp)
target_link_libraries(s600_client PRIVATE s600_core)
target_compile_options(s600_client PRIVATE -Wall -Wextra -Wpedantic -Werror)

add_executable(s600_bench src/bench_main.cpp)
target_link_libraries(s600_bench PRIVATE s600_core)
target_compile_options(s600_bench PRIVATE -Wall -Wextra -Wpedantic -Werror)

if(S600_ENABLE_SANITIZERS)
  foreach(target s600_core s600_server s600_client s600_bench)
    target_compile_options(${target} PRIVATE -fsanitize=address,undefined -fno-omit-frame-pointer)
    target_link_options(${target} PRIVATE -fsanitize=address,undefined)
  endforeach()
endif()

enable_testing()
find_package(Python3 REQUIRED COMPONENTS Interpreter)

foreach(test_name test_protocol test_lease_manager test_fuzz_smoke)
  add_executable(${test_name} tests/${test_name}.cpp)
  target_link_libraries(${test_name} PRIVATE s600_core)
  target_include_directories(${test_name} PRIVATE tests)
  target_compile_options(${test_name} PRIVATE -Wall -Wextra -Wpedantic -Werror)
  if(S600_ENABLE_SANITIZERS)
    target_compile_options(${test_name} PRIVATE -fsanitize=address,undefined -fno-omit-frame-pointer)
    target_link_options(${test_name} PRIVATE -fsanitize=address,undefined)
  endif()
  add_test(NAME ${test_name} COMMAND ${test_name})
endforeach()

add_test(
  NAME test_integration
  COMMAND ${Python3_EXECUTABLE} ${CMAKE_CURRENT_SOURCE_DIR}/tests/test_integration.py
          --server $<TARGET_FILE:s600_server>
          --client $<TARGET_FILE:s600_client>
          --bench $<TARGET_FILE:s600_bench>
          --cert-script ${CMAKE_CURRENT_SOURCE_DIR}/scripts/gen_dev_certs.sh
          --acl ${CMAKE_CURRENT_SOURCE_DIR}/config/acl.conf
          --work-dir ${CMAKE_CURRENT_BINARY_DIR}/test-output
)
set_tests_properties(test_integration PROPERTIES TIMEOUT 90)

add_test(
  NAME test_ssh_local
  COMMAND ${Python3_EXECUTABLE} ${CMAKE_CURRENT_SOURCE_DIR}/tests/test_ssh_local.py
          --server $<TARGET_FILE:s600_server>
          --client $<TARGET_FILE:s600_client>
          --bench $<TARGET_FILE:s600_bench>
          --work-dir ${CMAKE_CURRENT_BINARY_DIR}/test-output
)
set_tests_properties(test_ssh_local PROPERTIES TIMEOUT 150)

add_test(
  NAME test_python_mavlink
  COMMAND ${Python3_EXECUTABLE} -m unittest discover -s ${CMAKE_CURRENT_SOURCE_DIR}/tests/python -p test_*.py -v
)
set_tests_properties(test_python_mavlink PROPERTIES TIMEOUT 90)
