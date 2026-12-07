#include "s600/client.hpp"

#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>

#include <array>
#include <cerrno>
#include <cstring>
#include <filesystem>
#include <iostream>
#include <stdexcept>
#include <string>
#include <vector>

namespace {

constexpr std::uint64_t kStateMagic = 0x5336303053455353ULL;

struct SessionState {
  s600::SessionKind kind{s600::SessionKind::kControl};
  std::uint64_t session_id{0};
  std::uint64_t epoch{0};
  std::uint64_t sequence{0};
  s600::SessionKey key{};
};

struct DiskState {
  std::uint64_t magic;
  std::uint64_t session_id;
  std::uint64_t epoch;
  std::uint64_t sequence;
  std::uint8_t kind;
  s600::SessionKey key;
};

struct Options {
  s600::ClientConfig client;
  std::string certificate_directory;
  std::string identity;
  std::string command;
  std::string state_path;
  std::uint64_t session_id{0};
  std::uint32_t lease_ms{0};
  s600::Channels channels{};
  bool wait_echo{false};
  std::uint32_t timeout_ms{300};
};

std::uint16_t parse_port(const std::string& value) {
  const auto parsed = std::stoul(value);
  if (parsed == 0 || parsed > 65535) {
    throw std::runtime_error("invalid port");
  }
  return static_cast<std::uint16_t>(parsed);
}

s600::Channels parse_channels(const std::string& value) {
  s600::Channels channels{};
  std::size_t start = 0;
  for (std::size_t i = 0; i < channels.size(); ++i) {
    const auto separator = value.find(',', start);
    if ((i < channels.size() - 1 && separator == std::string::npos) ||
        (i == channels.size() - 1 && separator != std::string::npos)) {
      throw std::runtime_error("channels must contain four comma-separated integers");
    }
    const auto part = value.substr(start, separator - start);
    std::size_t consumed = 0;
    const long parsed = std::stol(part, &consumed);
    if (consumed != part.size() || parsed < -32768 || parsed > 32767) {
      throw std::runtime_error("invalid channel value");
    }
    channels[i] = static_cast<std::int16_t>(parsed);
    start = separator + 1;
  }
  return channels;
}

Options parse_options(int argc, char** argv) {
  Options options;
  for (int i = 1; i < argc; ++i) {
    const std::string argument = argv[i];
    const auto value = [&]() -> std::string {
      if (++i >= argc) {
        throw std::runtime_error("missing value for " + argument);
      }
      return argv[i];
    };
    if (argument == "--local") {
      options.client.local_mode = true;
    } else if (argument == "--socket") {
      options.client.unix_socket_path = value();
    } else if (argument == "--host") {
      options.client.host = value();
    } else if (argument == "--management-port") {
      options.client.management_port = parse_port(value());
    } else if (argument == "--udp-port") {
      options.client.udp_port = parse_port(value());
    } else if (argument == "--server-name") {
      options.client.server_name = value();
    } else if (argument == "--certs") {
      options.certificate_directory = value();
    } else if (argument == "--identity") {
      options.identity = value();
    } else if (argument == "--ca") {
      options.client.tls.ca = value();
    } else if (argument == "--cert") {
      options.client.tls.certificate = value();
    } else if (argument == "--key") {
      options.client.tls.key = value();
    } else if (argument == "--state") {
      options.state_path = value();
    } else if (argument == "--session-id") {
      options.session_id = std::stoull(value());
    } else if (argument == "--lease-ms") {
      options.lease_ms = std::stoul(value());
    } else if (argument == "--channels") {
      options.channels = parse_channels(value());
    } else if (argument == "--timeout-ms") {
      options.timeout_ms = std::stoul(value());
    } else if (argument == "--wait-echo") {
      options.wait_echo = true;
    } else if (!argument.starts_with('-') && options.command.empty()) {
      options.command = argument;
    } else {
      throw std::runtime_error("unknown argument: " + argument);
    }
  }
  if (options.state_path.empty() && !options.command.empty()) {
    options.state_path = "/tmp/s600-" + std::to_string(getuid()) + ".session";
  }
  if (!options.certificate_directory.empty()) {
    if (options.client.tls.ca.empty()) {
      options.client.tls.ca = options.certificate_directory + "/ca.crt";
    }
    if (!options.identity.empty()) {
      if (options.client.tls.certificate.empty()) {
        options.client.tls.certificate =
            options.certificate_directory + "/" + options.identity + ".crt";
      }
      if (options.client.tls.key.empty()) {
        options.client.tls.key = options.certificate_directory + "/" + options.identity + ".key";
      }
    }
  }
  return options;
}

void save_state(const std::string& path, const SessionState& state) {
  DiskState disk{kStateMagic, state.session_id, state.epoch, state.sequence,
                 static_cast<std::uint8_t>(state.kind), state.key};
  const int descriptor = open(path.c_str(), O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC | O_NOFOLLOW, 0600);
  if (descriptor < 0) {
    throw std::runtime_error("cannot create session state: " + std::string(std::strerror(errno)));
  }
  fchmod(descriptor, 0600);
  const auto* data = reinterpret_cast<const std::uint8_t*>(&disk);
  std::size_t remaining = sizeof(disk);
  while (remaining > 0) {
    const auto written = write(descriptor, data, remaining);
    if (written <= 0) {
      close(descriptor);
      throw std::runtime_error("cannot write session state");
    }
    data += written;
    remaining -= static_cast<std::size_t>(written);
  }
  if (close(descriptor) != 0) {
    throw std::runtime_error("cannot close session state");
  }
}

SessionState load_state(const std::string& path) {
  const int descriptor = open(path.c_str(), O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
  if (descriptor < 0) {
    throw std::runtime_error("cannot open session state; request a lease first");
  }
  struct stat info {};
  DiskState disk{};
  const bool valid = fstat(descriptor, &info) == 0 && S_ISREG(info.st_mode) &&
                     (info.st_mode & 077) == 0 &&
                     read(descriptor, &disk, sizeof(disk)) == sizeof(disk);
  close(descriptor);
  if (!valid || disk.magic != kStateMagic || disk.kind > 1) {
    throw std::runtime_error("invalid or insecure session state");
  }
  SessionState state;
  state.kind = static_cast<s600::SessionKind>(disk.kind);
  state.session_id = disk.session_id;
  state.epoch = disk.epoch;
  state.sequence = disk.sequence;
  state.key = disk.key;
  return state;
}

void print_response(const s600::ManagementResponse& response) {
  std::cout << "{\"status\":\"" << s600::status_name(response.status)
            << "\",\"session_id\":" << response.session_id << ",\"epoch\":" << response.epoch
            << ",\"lease_remaining_ms\":" << response.lease_remaining_ms
            << ",\"armed\":" << ((response.flags & 1U) != 0)
            << ",\"emergency_stopped\":" << ((response.flags & 2U) != 0)
            << ",\"shadow\":" << ((response.flags & 4U) != 0)
            << ",\"active_session_id\":" << response.active_session_id
            << ",\"last_sequence\":" << response.last_sequence
            << ",\"last_timestamp_ns\":" << response.last_timestamp_ns
            << ",\"last_channels\":[" << response.last_channels[0] << ','
            << response.last_channels[1] << ',' << response.last_channels[2] << ','
            << response.last_channels[3] << "]}\n";
}

void usage() {
  std::cerr << "usage: s600_client --local [--socket PATH] [--state FILE] COMMAND [options]\n"
               "       s600_client --certs DIR --identity NAME [--state FILE] COMMAND [options]\n"
               "commands: status, request-control, request-shadow, renew, release, arm, disarm,\n"
               "          send, revoke, estop, clear-estop\n"
               "options: --host HOST --management-port N --udp-port N --lease-ms N\n"
               "         --channels A,B,C,D --wait-echo --timeout-ms N --session-id N\n";
}

}  // namespace

int main(int argc, char** argv) {
  try {
    Options options = parse_options(argc, argv);
    if (!options.client.local_mode && options.client.tls.ca.empty() &&
        options.client.tls.certificate.empty() && options.client.tls.key.empty()) {
      options.client.local_mode = true;
    }
    if (options.command.empty() ||
        (!options.client.local_mode &&
         (options.client.tls.ca.empty() || options.client.tls.certificate.empty() ||
          options.client.tls.key.empty()))) {
      usage();
      return 64;
    }
    s600::ControlClient client(options.client);
    s600::ManagementRequest request;
    s600::ManagementResponse response;
    SessionState state;
    bool has_state = false;
    if (!options.state_path.empty() && options.command != "request-control" &&
        options.command != "request-shadow" && options.command != "status" &&
        options.command != "estop" && options.command != "clear-estop" &&
        options.command != "revoke") {
      state = load_state(options.state_path);
      has_state = true;
      request.session_id = state.session_id;
    }

    if (options.command == "request-control" || options.command == "request-shadow") {
      request.command = options.command == "request-control"
                            ? s600::ManagementCommand::kRequestControl
                            : s600::ManagementCommand::kRequestShadow;
      request.lease_ms = options.lease_ms;
      response = client.request(request);
      if (response.status == s600::Status::kOk) {
        if (options.state_path.empty()) {
          throw std::runtime_error("--state is required when requesting a lease");
        }
        state.kind = options.command == "request-control" ? s600::SessionKind::kControl
                                                          : s600::SessionKind::kShadow;
        state.session_id = response.session_id;
        state.epoch = response.epoch;
        state.sequence = 0;
        state.key = response.session_key;
        save_state(options.state_path, state);
      }
    } else if (options.command == "status") {
      request.command = s600::ManagementCommand::kStatus;
      response = client.request(request);
    } else if (options.command == "renew" || options.command == "release" ||
               options.command == "arm" || options.command == "disarm") {
      request.command = options.command == "renew"     ? s600::ManagementCommand::kRenew
                        : options.command == "release" ? s600::ManagementCommand::kRelease
                        : options.command == "arm"     ? s600::ManagementCommand::kArm
                                                       : s600::ManagementCommand::kDisarm;
      request.lease_ms = options.lease_ms;
      response = client.request(request);
      if (options.command == "release" && response.status == s600::Status::kOk) {
        std::filesystem::remove(options.state_path);
      }
    } else if (options.command == "send") {
      if (!has_state) {
        throw std::runtime_error("send requires --state");
      }
      s600::ControlPacket packet;
      packet.session_id = state.session_id;
      packet.epoch = state.epoch;
      packet.sequence = ++state.sequence;
      packet.timestamp_ns = s600::realtime_nanoseconds();
      packet.channels = options.channels;
      packet.flags = options.wait_echo ? s600::kEchoRequest : 0;
      client.send_command(packet, state.key);
      save_state(options.state_path, state);
      if (options.wait_echo &&
          !client.receive_echo(state.session_id, packet.sequence, state.key,
                               std::chrono::milliseconds(options.timeout_ms))) {
        std::cerr << "control echo timed out; command may have been rejected or lost\n";
        return 3;
      }
      std::cout << "{\"status\":\"ok\",\"sent\":true,\"sequence\":" << packet.sequence
                << ",\"echo\":" << options.wait_echo << "}\n";
      return 0;
    } else if (options.command == "revoke") {
      request.command = s600::ManagementCommand::kRevoke;
      request.target_session_id = options.session_id;
      response = client.request(request);
    } else if (options.command == "estop" || options.command == "clear-estop") {
      request.command = options.command == "estop" ? s600::ManagementCommand::kEmergencyStop
                                                   : s600::ManagementCommand::kClearEmergencyStop;
      response = client.request(request);
    } else {
      usage();
      return 64;
    }
    print_response(response);
    return response.status == s600::Status::kOk ? 0 : 2;
  } catch (const std::exception& error) {
    std::cerr << "s600_client: " << error.what() << '\n';
    return 1;
  }
}
