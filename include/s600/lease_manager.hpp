#pragma once

#include "s600/protocol.hpp"

#include <atomic>
#include <chrono>
#include <cstdint>
#include <memory>
#include <mutex>
#include <random>
#include <string>
#include <unordered_map>

namespace s600 {

using SteadyClock = std::chrono::steady_clock;
using TimePoint = SteadyClock::time_point;

struct Session {
  std::uint64_t id{0};
  std::string identity;
  Role role{Role::kObserver};
  SessionKind kind{SessionKind::kShadow};
  SessionKey key{};
  std::uint64_t epoch{0};
  std::atomic<std::int64_t> expires_ns{0};
  std::atomic<bool> active{true};
  std::atomic<std::uint64_t> last_sequence{0};
  std::atomic<std::int64_t> last_command_ns{0};
};

struct LeaseGrant {
  Status status{Status::kDenied};
  std::shared_ptr<Session> session;
};

struct StatusSnapshot {
  std::uint64_t active_session_id{0};
  bool armed{false};
  bool emergency_stopped{false};
  std::uint64_t last_sequence{0};
  Channels last_channels{};
  std::int64_t last_timestamp_ns{0};
};

enum class CommandResult {
  kAcceptedControl,
  kAcceptedShadow,
  kDenied,
  kExpired,
  kReplay,
  kOutOfRange,
};

class LeaseManager {
 public:
  struct Config {
    std::chrono::milliseconds default_lease{2000};
    std::chrono::milliseconds maximum_lease{10000};
    std::chrono::milliseconds deadman{200};
  };

  LeaseManager();
  explicit LeaseManager(Config config);

  LeaseGrant request(const std::string& identity, Role role, SessionKind kind,
                     std::uint32_t lease_ms, TimePoint now);
  Status renew(const std::string& identity, std::uint64_t session_id,
               std::uint32_t lease_ms, TimePoint now);
  Status release(const std::string& identity, std::uint64_t session_id);
  Status revoke(Role actor_role, std::uint64_t session_id);
  Status arm(const std::string& identity, std::uint64_t session_id, TimePoint now);
  Status disarm(const std::string& identity, Role role, std::uint64_t session_id);
  Status emergency_stop(Role role);
  Status clear_emergency_stop(Role role);

  std::shared_ptr<Session> find_session(std::uint64_t session_id) const;
  CommandResult validate_command(const std::shared_ptr<Session>& session,
                                 const ControlPacket& packet, TimePoint now);
  void check_timeouts(TimePoint now);

  StatusSnapshot status() const;
  std::uint32_t lease_remaining_ms(const Session& session, TimePoint now) const;
  bool armed() const { return armed_.load(std::memory_order_acquire); }

 private:
  using SessionMap = std::unordered_map<std::uint64_t, std::shared_ptr<Session>>;

  std::chrono::milliseconds lease_duration(std::uint32_t lease_ms) const;
  Status remove_locked(std::uint64_t session_id);
  void remove_expired_locked(TimePoint now);

  Config config_;
  mutable std::mutex write_mutex_;
  std::shared_ptr<const SessionMap> sessions_;
  std::mt19937_64 random_;
  std::uint64_t next_epoch_{0};
  std::atomic<std::uint64_t> active_control_id_{0};
  std::atomic<bool> armed_{false};
  std::atomic<bool> emergency_stopped_{false};
  std::atomic<std::uint64_t> last_sequence_{0};
  std::array<std::atomic<std::int16_t>, 4> last_channels_{};
  std::atomic<std::int64_t> last_timestamp_ns_{0};
};

}  // namespace s600
