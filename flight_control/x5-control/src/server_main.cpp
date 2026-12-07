#include "server.hpp"

#include <csignal>
#include <cstdlib>
#include <exception>
#include <iostream>
#include <string>

namespace {

volatile std::sig_atomic_t stop_requested = 0;

void request_stop(int) { stop_requested = 1; }

std::uint16_t port(const std::string& value) {
  const auto parsed = std::stoul(value);
  if (parsed == 0 || parsed > 65535) {
    throw std::runtime_error("invalid port");
  }
  return static_cast<std::uint16_t>(parsed);
}

}  // namespace

int main(int argc, char** argv) {
  s600::ServerConfig config;
  for (int i = 1; i < argc; ++i) {
    const std::string argument = argv[i];
    const auto value = [&]() -> std::string {
      if (++i >= argc) {
        throw std::runtime_error("missing value for " + argument);
      }
      return argv[i];
    };
    if (argument == "--local") {
      config.local_mode = true;
    } else if (argument == "--socket") {
      config.unix_socket_path = value();
    } else if (argument == "--host") {
      config.host = value();
    } else if (argument == "--management-port") {
      config.management_port = port(value());
    } else if (argument == "--udp-port") {
      config.udp_port = port(value());
    } else if (argument == "--acl") {
      config.acl_path = value();
    } else if (argument == "--ca") {
      config.tls.ca = value();
    } else if (argument == "--cert") {
      config.tls.certificate = value();
    } else if (argument == "--key") {
      config.tls.key = value();
    } else if (argument == "--deadman-ms") {
      config.leases.deadman = std::chrono::milliseconds(std::stoul(value()));
    } else if (argument == "--default-lease-ms") {
      config.leases.default_lease = std::chrono::milliseconds(std::stoul(value()));
    } else if (argument == "--maximum-lease-ms") {
      config.leases.maximum_lease = std::chrono::milliseconds(std::stoul(value()));
    } else {
      std::cerr << "usage: s600_server --local [--socket /tmp/s600-control.sock] [--udp-port 9444]\n"
                   "       s600_server --acl FILE --ca FILE --cert FILE --key FILE "
                   "[--host 127.0.0.1] [--management-port 9443] [--udp-port 9444]\n"
                   "common: [--deadman-ms 200] [--default-lease-ms 2000] "
                   "[--maximum-lease-ms 10000]\n";
      return 64;
    }
  }
  if (!config.local_mode && config.acl_path.empty() && config.tls.ca.empty() &&
      config.tls.certificate.empty() && config.tls.key.empty()) {
    config.local_mode = true;
  }
  if (!config.local_mode &&
      (config.acl_path.empty() || config.tls.ca.empty() || config.tls.certificate.empty() ||
       config.tls.key.empty())) {
    std::cerr << "ACL and all TLS file paths are required outside --local mode\n";
    return 64;
  }
  std::signal(SIGINT, request_stop);
  std::signal(SIGTERM, request_stop);
  try {
    s600::Server server(std::move(config));
    server.run(stop_requested);
    const auto stats = server.stats();
    std::cout << "{\"malformed\":" << stats.malformed
              << ",\"authentication_failed\":" << stats.authentication_failed
              << ",\"rejected\":" << stats.rejected
              << ",\"accepted_control\":" << stats.accepted_control
              << ",\"accepted_shadow\":" << stats.accepted_shadow
              << ",\"echoed\":" << stats.echoed << "}\n";
    return 0;
  } catch (const std::exception& error) {
    std::cerr << "s600_server: " << error.what() << '\n';
    return 1;
  }
}
