#pragma once

#include "s600/protocol.hpp"
#include "tls.hpp"

#include <cstdint>
#include <optional>
#include <string>

namespace s600 {

struct ClientConfig {
  bool local_mode{false};
  std::string unix_socket_path{"/tmp/s600-control.sock"};
  std::string host{"127.0.0.1"};
  std::uint16_t management_port{9443};
  std::uint16_t udp_port{9444};
  std::string server_name{"localhost"};
  TlsFiles tls;
};

class ControlClient {
 public:
  explicit ControlClient(ClientConfig config);

  ManagementResponse request(const ManagementRequest& management_request);
  std::int64_t send_command(const ControlPacket& packet, const SessionKey& key);
  std::optional<std::int64_t> receive_echo(std::uint64_t session_id,
                                           std::uint64_t sequence,
                                           const SessionKey& key,
                                           std::chrono::microseconds timeout);

 private:
  ClientConfig config_;
  SslContextPtr context_;
  FileDescriptor udp_socket_;
};

}  // namespace s600
