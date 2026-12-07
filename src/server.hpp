#pragma once

#include "s600/actuator_sink.hpp"
#include "s600/lease_manager.hpp"
#include "tls.hpp"

#include <atomic>
#include <csignal>
#include <cstdint>
#include <mutex>
#include <string>
#include <unordered_map>

namespace s600 {

struct ServerConfig {
  bool local_mode{false};
  std::string unix_socket_path{"/tmp/s600-control.sock"};
  std::string host{"127.0.0.1"};
  std::uint16_t management_port{9443};
  std::uint16_t udp_port{9444};
  std::string acl_path;
  TlsFiles tls;
  LeaseManager::Config leases;
  unsigned int maximum_management_connections{64};
};

struct ServerStatsSnapshot {
  std::uint64_t malformed{0};
  std::uint64_t authentication_failed{0};
  std::uint64_t rejected{0};
  std::uint64_t accepted_control{0};
  std::uint64_t accepted_shadow{0};
  std::uint64_t echoed{0};
};

class Server {
 public:
  explicit Server(ServerConfig config);
  void run(const volatile std::sig_atomic_t& stop_requested);
  ServerStatsSnapshot stats() const;

 private:
  void accept_management(int listener, const volatile std::sig_atomic_t& stop_requested);
  void handle_management(int socket);
  ManagementResponse process_management(const std::string& identity, Role role,
                                        const ManagementRequest& request);
  void append_status(ManagementResponse& response) const;
  void audit(const std::string& identity, ManagementCommand command, Status status,
             std::uint64_t session_id);

  ServerConfig config_;
  SslContextPtr tls_context_;
  LeaseManager leases_;
  SimulatedActuatorSink sink_;
  std::unordered_map<std::string, Role> acl_;
  std::atomic<unsigned int> management_connections_{0};
  std::atomic<bool> management_failed_{false};
  std::atomic<std::uint64_t> malformed_{0};
  std::atomic<std::uint64_t> authentication_failed_{0};
  std::atomic<std::uint64_t> rejected_{0};
  std::atomic<std::uint64_t> accepted_control_{0};
  std::atomic<std::uint64_t> accepted_shadow_{0};
  std::atomic<std::uint64_t> echoed_{0};
  std::mutex audit_mutex_;
};

}  // namespace s600
