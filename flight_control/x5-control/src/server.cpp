#include "server.hpp"

#include <arpa/inet.h>
#include <poll.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <unistd.h>

#include <array>
#include <cerrno>
#include <chrono>
#include <fstream>
#include <iostream>
#include <stdexcept>
#include <thread>
#include <vector>

namespace s600 {
namespace {

std::unordered_map<std::string, Role> load_acl(const std::string& path) {
  std::ifstream input(path);
  if (!input) {
    throw std::runtime_error("cannot open ACL file: " + path);
  }
  std::unordered_map<std::string, Role> acl;
  std::string identity;
  std::string role_text;
  std::size_t line = 0;
  while (input >> identity >> role_text) {
    ++line;
    Role role;
    if (!parse_role(role_text, role) || acl.contains(identity)) {
      throw std::runtime_error("invalid ACL entry near line " + std::to_string(line));
    }
    acl.emplace(identity, role);
  }
  if (!input.eof() || acl.empty()) {
    throw std::runtime_error("invalid or empty ACL file");
  }
  return acl;
}

struct ConnectionGuard {
  std::atomic<unsigned int>& count;
  explicit ConnectionGuard(std::atomic<unsigned int>& value) : count(value) {
    count.fetch_add(1);
  }
  ~ConnectionGuard() { count.fetch_sub(1); }
};

}  // namespace

Server::Server(ServerConfig config) : config_(std::move(config)), leases_(config_.leases) {
  if (config_.local_mode) {
    config_.host = "127.0.0.1";
  } else {
    tls_context_ = make_server_context(config_.tls);
    acl_ = load_acl(config_.acl_path);
  }
}

void Server::run(const volatile std::sig_atomic_t& stop_requested) {
  auto listener = config_.local_mode ? make_unix_listener(config_.unix_socket_path)
                                     : make_tcp_listener(config_.host, config_.management_port);
  auto udp = make_udp_socket(config_.host, config_.udp_port, true);
  sink_.failsafe();
  bool output_armed = false;
  std::thread management(&Server::accept_management, this, *listener,
                         std::cref(stop_requested));
  std::cout << "s600_server ready mode=" << (config_.local_mode ? "ssh-local" : "mtls")
            << " management="
            << (config_.local_mode ? config_.unix_socket_path
                                   : std::to_string(config_.management_port))
            << " udp=" << config_.udp_port << " bind=" << config_.host
            << " actuator=simulated" << std::endl;

  std::array<std::uint8_t, 2048> buffer{};
  while (!stop_requested && !management_failed_.load()) {
    pollfd descriptor{*udp, POLLIN, 0};
    const int ready = poll(&descriptor, 1, 1);
    if (ready < 0 && errno != EINTR) {
      management_failed_.store(true);
      break;
    }
    if (ready > 0 && (descriptor.revents & POLLIN) != 0) {
      sockaddr_in source{};
      socklen_t source_size = sizeof(source);
      const auto received = recvfrom(*udp, buffer.data(), buffer.size(), 0,
                                     reinterpret_cast<sockaddr*>(&source), &source_size);
      if (received >= 0) {
        ControlPacket packet;
        if (!decode_control_packet(buffer.data(), static_cast<std::size_t>(received), packet)) {
          malformed_.fetch_add(1, std::memory_order_relaxed);
        } else {
          auto session = leases_.find_session(packet.session_id);
          if (session == nullptr ||
              !verify_control_packet(buffer.data(), static_cast<std::size_t>(received),
                                     session->key)) {
            authentication_failed_.fetch_add(1, std::memory_order_relaxed);
          } else {
            const auto result = leases_.validate_command(session, packet, SteadyClock::now());
            if (result == CommandResult::kAcceptedControl) {
              sink_.apply(packet);
              accepted_control_.fetch_add(1, std::memory_order_relaxed);
            } else if (result == CommandResult::kAcceptedShadow) {
              sink_.shadow(packet);
              accepted_shadow_.fetch_add(1, std::memory_order_relaxed);
            } else {
              rejected_.fetch_add(1, std::memory_order_relaxed);
            }
            if ((result == CommandResult::kAcceptedControl ||
                 result == CommandResult::kAcceptedShadow) &&
                (packet.flags & kEchoRequest) != 0) {
              sendto(*udp, buffer.data(), static_cast<std::size_t>(received), 0,
                     reinterpret_cast<const sockaddr*>(&source), source_size);
              echoed_.fetch_add(1, std::memory_order_relaxed);
            }
          }
        }
      }
    }

    leases_.check_timeouts(SteadyClock::now());
    const bool current_armed = leases_.armed();
    if (output_armed && !current_armed) {
      sink_.failsafe();
    }
    output_armed = current_armed;
  }
  management.join();
  if (config_.local_mode) {
    unlink(config_.unix_socket_path.c_str());
  }
  if (management_failed_.load() && !stop_requested) {
    throw std::runtime_error("server I/O loop failed");
  }
}

ServerStatsSnapshot Server::stats() const {
  return {malformed_.load(), authentication_failed_.load(), rejected_.load(),
          accepted_control_.load(), accepted_shadow_.load(), echoed_.load()};
}

void Server::accept_management(int listener,
                               const volatile std::sig_atomic_t& stop_requested) {
  std::vector<std::thread> workers;
  while (!stop_requested && !management_failed_.load()) {
    pollfd descriptor{listener, POLLIN, 0};
    const int ready = poll(&descriptor, 1, 50);
    if (ready < 0) {
      if (errno != EINTR) {
        management_failed_.store(true);
        break;
      }
      continue;
    }
    if (ready == 0) {
      continue;
    }
    const int socket = accept(listener, nullptr, nullptr);
    if (socket < 0) {
      continue;
    }
    if (management_connections_.load() >= config_.maximum_management_connections) {
      close(socket);
      continue;
    }
    try {
      workers.emplace_back(&Server::handle_management, this, socket);
    } catch (...) {
      close(socket);
      management_failed_.store(true);
      break;
    }
  }
  for (auto& worker : workers) {
    worker.join();
  }
}

void Server::handle_management(int raw_socket) {
  ConnectionGuard connection(management_connections_);
  FileDescriptor socket(new int(raw_socket));
  try {
    SslPtr ssl;
    if (config_.local_mode) {
      timeval timeout{};
      timeout.tv_sec = 3;
      setsockopt(*socket, SOL_SOCKET, SO_RCVTIMEO, &timeout, sizeof(timeout));
      setsockopt(*socket, SOL_SOCKET, SO_SNDTIMEO, &timeout, sizeof(timeout));
    } else {
      ssl = start_tls_server(tls_context_.get(), *socket);
    }
    const auto read_exact = [&](std::uint8_t* data, std::size_t size) {
      return config_.local_mode ? socket_read_exact(*socket, data, size)
                                : ssl_read_exact(ssl.get(), data, size);
    };
    const auto write_all = [&](const std::uint8_t* data, std::size_t size) {
      return config_.local_mode ? socket_write_all(*socket, data, size)
                                : ssl_write_all(ssl.get(), data, size);
    };
    std::array<std::uint8_t, kManagementRequestSize> encoded_request{};
    if (!read_exact(encoded_request.data(), encoded_request.size())) {
      return;
    }
    ManagementRequest request;
    if (!decode_management_request(encoded_request.data(), encoded_request.size(), request)) {
      return;
    }
    const auto identity = config_.local_mode ? peer_uid_identity(*socket) : peer_common_name(ssl.get());
    const auto role_entry = acl_.find(identity);
    ManagementResponse response;
    if (!config_.local_mode && role_entry == acl_.end()) {
      response.status = Status::kDenied;
      audit(identity.empty() ? "unknown" : identity, request.command, response.status, 0);
    } else {
      const auto role = config_.local_mode ? Role::kController : role_entry->second;
      response = process_management(identity, role, request);
      audit(identity, request.command, response.status, response.session_id);
    }
    const auto encoded_response = encode_management_response(response);
    write_all(encoded_response.data(), encoded_response.size());
  } catch (const std::exception&) {
    return;
  }
}

ManagementResponse Server::process_management(const std::string& identity, Role role,
                                              const ManagementRequest& request) {
  ManagementResponse response;
  LeaseGrant grant;
  const auto now = SteadyClock::now();
  switch (request.command) {
    case ManagementCommand::kStatus:
      response.status = Status::kOk;
      break;
    case ManagementCommand::kRequestControl:
      grant = leases_.request(identity, role, SessionKind::kControl, request.lease_ms, now);
      response.status = grant.status;
      break;
    case ManagementCommand::kRequestShadow:
      grant = leases_.request(identity, role, SessionKind::kShadow, request.lease_ms, now);
      response.status = grant.status;
      break;
    case ManagementCommand::kRenew:
      response.status = leases_.renew(identity, request.session_id, request.lease_ms, now);
      break;
    case ManagementCommand::kRelease:
      response.status = leases_.release(identity, request.session_id);
      break;
    case ManagementCommand::kArm:
      response.status = leases_.arm(identity, request.session_id, now);
      break;
    case ManagementCommand::kDisarm:
      response.status = leases_.disarm(identity, role, request.session_id);
      break;
    case ManagementCommand::kRevoke:
      response.status = leases_.revoke(config_.local_mode ? Role::kSupervisor : role,
                                       request.target_session_id);
      break;
    case ManagementCommand::kEmergencyStop:
      response.status = leases_.emergency_stop(config_.local_mode ? Role::kSupervisor : role);
      break;
    case ManagementCommand::kClearEmergencyStop:
      response.status =
          leases_.clear_emergency_stop(config_.local_mode ? Role::kSupervisor : role);
      break;
  }

  if (grant.session != nullptr) {
    response.session_id = grant.session->id;
    response.epoch = grant.session->epoch;
    response.session_key = grant.session->key;
    response.flags |= 4U;
  } else {
    response.session_id = request.session_id;
    const auto session = leases_.find_session(request.session_id);
    if (session != nullptr) {
      response.epoch = session->epoch;
      response.lease_remaining_ms = leases_.lease_remaining_ms(*session, now);
      if (session->kind == SessionKind::kShadow) {
        response.flags |= 4U;
      }
    }
  }
  if (grant.session != nullptr) {
    response.lease_remaining_ms = leases_.lease_remaining_ms(*grant.session, now);
    if (grant.session->kind == SessionKind::kShadow) {
      response.flags |= 4U;
    } else {
      response.flags &= ~4U;
    }
  }
  append_status(response);
  return response;
}

void Server::append_status(ManagementResponse& response) const {
  const auto snapshot = leases_.status();
  response.active_session_id = snapshot.active_session_id;
  response.last_sequence = snapshot.last_sequence;
  response.last_channels = snapshot.last_channels;
  response.last_timestamp_ns = snapshot.last_timestamp_ns;
  if (snapshot.armed) {
    response.flags |= 1U;
  }
  if (snapshot.emergency_stopped) {
    response.flags |= 2U;
  }
}

void Server::audit(const std::string& identity, ManagementCommand command, Status status,
                   std::uint64_t session_id) {
  std::lock_guard lock(audit_mutex_);
  std::cerr << "audit identity=" << identity << " command="
            << static_cast<unsigned int>(command) << " status=" << status_name(status)
            << " session=" << session_id << '\n';
}

}  // namespace s600
