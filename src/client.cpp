#include "s600/client.hpp"

#include <poll.h>
#include <sys/socket.h>

#include <array>
#include <cerrno>
#include <chrono>
#include <stdexcept>

namespace s600 {

ControlClient::ControlClient(ClientConfig config)
    : config_(std::move(config)),
      udp_socket_(make_udp_socket(config_.local_mode ? "127.0.0.1" : config_.host,
                                  config_.udp_port, false)) {
  if (!config_.local_mode) {
    context_ = make_client_context(config_.tls);
  }
}

ManagementResponse ControlClient::request(const ManagementRequest& management_request) {
  const auto encoded = encode_management_request(management_request);
  std::array<std::uint8_t, kManagementResponseSize> buffer{};
  if (config_.local_mode) {
    auto socket = connect_unix(config_.unix_socket_path);
    if (!socket_write_all(*socket, encoded.data(), encoded.size()) ||
        !socket_read_exact(*socket, buffer.data(), buffer.size())) {
      throw std::runtime_error("Unix Socket management I/O failed");
    }
  } else {
    auto socket = connect_tcp(config_.host, config_.management_port);
    auto ssl = start_tls_client(context_.get(), *socket, config_.server_name);
    if (!ssl_write_all(ssl.get(), encoded.data(), encoded.size()) ||
        !ssl_read_exact(ssl.get(), buffer.data(), buffer.size())) {
      throw std::runtime_error("TLS management I/O failed");
    }
  }
  ManagementResponse response;
  if (!decode_management_response(buffer.data(), buffer.size(), response)) {
    throw std::runtime_error("invalid management response");
  }
  return response;
}

std::int64_t ControlClient::send_command(const ControlPacket& packet,
                                         const SessionKey& key) {
  const auto encoded = encode_control_packet(packet, key);
  const auto started = std::chrono::steady_clock::now();
  const auto sent = send(*udp_socket_, encoded.bytes.data(), encoded.bytes.size(), 0);
  if (sent != static_cast<ssize_t>(encoded.bytes.size())) {
    throw std::runtime_error("UDP control send failed");
  }
  return std::chrono::duration_cast<std::chrono::nanoseconds>(started.time_since_epoch())
      .count();
}

std::optional<std::int64_t> ControlClient::receive_echo(
    std::uint64_t session_id, std::uint64_t sequence, const SessionKey& key,
    std::chrono::microseconds timeout) {
  const auto deadline = std::chrono::steady_clock::now() + timeout;
  std::array<std::uint8_t, 2048> buffer{};
  while (true) {
    const auto now = std::chrono::steady_clock::now();
    if (now >= deadline) {
      return std::nullopt;
    }
    const auto remaining = std::chrono::duration_cast<std::chrono::microseconds>(deadline - now);
    pollfd descriptor{*udp_socket_, POLLIN, 0};
    const int ready = poll(&descriptor, 1, static_cast<int>(remaining.count() / 1000 + 1));
    if (ready <= 0) {
      if (ready < 0 && errno == EINTR) {
        continue;
      }
      return std::nullopt;
    }
    const auto received = recv(*udp_socket_, buffer.data(), buffer.size(), 0);
    const auto received_at = std::chrono::steady_clock::now();
    ControlPacket packet;
    if (received == static_cast<ssize_t>(kControlPacketSize) &&
        decode_control_packet(buffer.data(), static_cast<std::size_t>(received), packet) &&
        packet.session_id == session_id && packet.sequence == sequence &&
        verify_control_packet(buffer.data(), static_cast<std::size_t>(received), key)) {
      return std::chrono::duration_cast<std::chrono::nanoseconds>(received_at.time_since_epoch())
          .count();
    }
  }
}

}  // namespace s600
