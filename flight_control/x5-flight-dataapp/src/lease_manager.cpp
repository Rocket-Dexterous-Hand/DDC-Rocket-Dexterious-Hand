#include "s600/lease_manager.hpp"

#include <openssl/rand.h>

#include <algorithm>
#include <limits>

namespace s600 {
namespace {

std::int64_t to_nanoseconds(TimePoint value) {
  return std::chrono::duration_cast<std::chrono::nanoseconds>(value.time_since_epoch())
      .count();
}

bool valid_channels(const Channels& channels) {
  return std::all_of(channels.begin(), channels.end(),
                     [](std::int16_t value) { return value >= -1000 && value <= 1000; });
}

}  // namespace

LeaseManager::LeaseManager() : LeaseManager(Config{}) {}

LeaseManager::LeaseManager(Config config)
    : config_(config), sessions_(std::make_shared<const SessionMap>()) {
  std::random_device source;
  random_.seed((static_cast<std::uint64_t>(source()) << 32U) ^ source());
}

LeaseGrant LeaseManager::request(const std::string& identity, Role role, SessionKind kind,
                                 std::uint32_t lease_ms, TimePoint now) {
  if ((kind == SessionKind::kControl && role != Role::kController) ||
      (kind == SessionKind::kShadow && role != Role::kController &&
       role != Role::kDeveloper)) {
    return {Status::kDenied, nullptr};
  }
  const auto duration = lease_duration(lease_ms);
  if (duration.count() == 0) {
    return {Status::kBadRequest, nullptr};
  }

  std::lock_guard lock(write_mutex_);
  remove_expired_locked(now);
  if (kind == SessionKind::kControl && active_control_id_.load() != 0) {
    return {Status::kBusy, nullptr};
  }

  auto session = std::make_shared<Session>();
  session->identity = identity;
  session->role = role;
  session->kind = kind;
  session->epoch = ++next_epoch_;
  session->expires_ns.store(to_nanoseconds(now) +
                            std::chrono::duration_cast<std::chrono::nanoseconds>(duration)
                                .count());
  session->last_command_ns.store(to_nanoseconds(now));
  if (RAND_bytes(session->key.data(), static_cast<int>(session->key.size())) != 1) {
    return {Status::kInternal, nullptr};
  }

  auto next = std::make_shared<SessionMap>(*sessions_);
  do {
    session->id = random_();
  } while (session->id == 0 || next->contains(session->id));
  next->emplace(session->id, session);
  std::atomic_store(&sessions_, std::shared_ptr<const SessionMap>(next));
  if (kind == SessionKind::kControl) {
    active_control_id_.store(session->id, std::memory_order_release);
    armed_.store(false, std::memory_order_release);
  }
  return {Status::kOk, session};
}

Status LeaseManager::renew(const std::string& identity, std::uint64_t session_id,
                           std::uint32_t lease_ms, TimePoint now) {
  const auto duration = lease_duration(lease_ms);
  if (duration.count() == 0) {
    return Status::kBadRequest;
  }
  std::lock_guard lock(write_mutex_);
  const auto current = std::atomic_load(&sessions_);
  const auto iterator = current->find(session_id);
  if (iterator == current->end()) {
    return Status::kNotFound;
  }
  const auto& session = iterator->second;
  if (session->identity != identity) {
    return Status::kDenied;
  }
  if (!session->active.load()) {
    return Status::kNotFound;
  }
  if (to_nanoseconds(now) >= session->expires_ns.load()) {
    remove_locked(session_id);
    return Status::kExpired;
  }
  if (session->kind == SessionKind::kControl && active_control_id_.load() != session_id) {
    return Status::kDenied;
  }
  session->expires_ns.store(to_nanoseconds(now) +
                            std::chrono::duration_cast<std::chrono::nanoseconds>(duration)
                                .count());
  return Status::kOk;
}

Status LeaseManager::release(const std::string& identity, std::uint64_t session_id) {
  std::lock_guard lock(write_mutex_);
  const auto current = std::atomic_load(&sessions_);
  const auto iterator = current->find(session_id);
  if (iterator == current->end()) {
    return Status::kNotFound;
  }
  if (iterator->second->identity != identity) {
    return Status::kDenied;
  }
  return remove_locked(session_id);
}

Status LeaseManager::revoke(Role actor_role, std::uint64_t session_id) {
  if (actor_role != Role::kSupervisor && actor_role != Role::kAdmin) {
    return Status::kDenied;
  }
  std::lock_guard lock(write_mutex_);
  return remove_locked(session_id);
}

Status LeaseManager::arm(const std::string& identity, std::uint64_t session_id,
                         TimePoint now) {
  std::lock_guard lock(write_mutex_);
  const auto current = std::atomic_load(&sessions_);
  const auto iterator = current->find(session_id);
  if (iterator == current->end()) {
    return Status::kNotFound;
  }
  const auto& session = iterator->second;
  if (session->identity != identity || session->role != Role::kController ||
      session->kind != SessionKind::kControl || active_control_id_.load() != session_id) {
    return Status::kDenied;
  }
  if (!session->active.load() || to_nanoseconds(now) >= session->expires_ns.load()) {
    remove_locked(session_id);
    return Status::kExpired;
  }
  if (emergency_stopped_.load()) {
    return Status::kDenied;
  }
  session->last_command_ns.store(to_nanoseconds(now));
  armed_.store(true, std::memory_order_release);
  return Status::kOk;
}

Status LeaseManager::disarm(const std::string& identity, Role role,
                            std::uint64_t session_id) {
  std::lock_guard lock(write_mutex_);
  const auto current = std::atomic_load(&sessions_);
  const auto iterator = current->find(session_id);
  if (iterator == current->end()) {
    return Status::kNotFound;
  }
  if (iterator->second->identity != identity && role != Role::kSupervisor) {
    return Status::kDenied;
  }
  if (iterator->second->kind != SessionKind::kControl) {
    return Status::kDenied;
  }
  armed_.store(false, std::memory_order_release);
  return Status::kOk;
}

Status LeaseManager::emergency_stop(Role role) {
  if (role != Role::kSupervisor) {
    return Status::kDenied;
  }
  armed_.store(false, std::memory_order_release);
  emergency_stopped_.store(true, std::memory_order_release);
  return Status::kOk;
}

Status LeaseManager::clear_emergency_stop(Role role) {
  if (role != Role::kSupervisor) {
    return Status::kDenied;
  }
  emergency_stopped_.store(false, std::memory_order_release);
  armed_.store(false, std::memory_order_release);
  return Status::kOk;
}

std::shared_ptr<Session> LeaseManager::find_session(std::uint64_t session_id) const {
  const auto current = std::atomic_load(&sessions_);
  const auto iterator = current->find(session_id);
  return iterator == current->end() ? nullptr : iterator->second;
}

CommandResult LeaseManager::validate_command(const std::shared_ptr<Session>& session,
                                             const ControlPacket& packet, TimePoint now) {
  if (session == nullptr || !session->active.load(std::memory_order_acquire) ||
      packet.session_id != session->id || packet.epoch != session->epoch ||
      packet.sequence == 0 || (packet.flags & ~kEchoRequest) != 0) {
    return CommandResult::kDenied;
  }
  const auto now_ns = to_nanoseconds(now);
  if (now_ns >= session->expires_ns.load(std::memory_order_acquire)) {
    return CommandResult::kExpired;
  }
  if (!valid_channels(packet.channels)) {
    return CommandResult::kOutOfRange;
  }
  if (session->kind == SessionKind::kControl &&
      (active_control_id_.load(std::memory_order_acquire) != session->id ||
       !armed_.load(std::memory_order_acquire) ||
       emergency_stopped_.load(std::memory_order_acquire))) {
    return CommandResult::kDenied;
  }

  auto previous = session->last_sequence.load(std::memory_order_relaxed);
  do {
    if (packet.sequence <= previous) {
      return CommandResult::kReplay;
    }
  } while (!session->last_sequence.compare_exchange_weak(previous, packet.sequence,
                                                         std::memory_order_acq_rel));

  if (!session->active.load(std::memory_order_acquire) ||
      (session->kind == SessionKind::kControl &&
       (!armed_.load(std::memory_order_acquire) ||
        active_control_id_.load(std::memory_order_acquire) != session->id ||
        emergency_stopped_.load(std::memory_order_acquire)))) {
    return CommandResult::kDenied;
  }

  session->last_command_ns.store(now_ns, std::memory_order_release);
  if (session->kind == SessionKind::kShadow) {
    return CommandResult::kAcceptedShadow;
  }
  last_sequence_.store(packet.sequence, std::memory_order_release);
  for (std::size_t i = 0; i < packet.channels.size(); ++i) {
    last_channels_[i].store(packet.channels[i], std::memory_order_release);
  }
  last_timestamp_ns_.store(packet.timestamp_ns, std::memory_order_release);
  return CommandResult::kAcceptedControl;
}

void LeaseManager::check_timeouts(TimePoint now) {
  std::lock_guard lock(write_mutex_);
  const auto now_ns = to_nanoseconds(now);
  const auto current = std::atomic_load(&sessions_);
  std::vector<std::uint64_t> expired;
  for (const auto& [id, session] : *current) {
    if (now_ns >= session->expires_ns.load()) {
      expired.push_back(id);
      continue;
    }
    if (session->kind == SessionKind::kControl &&
        active_control_id_.load() == id && armed_.load() &&
        now_ns - session->last_command_ns.load() >
            std::chrono::duration_cast<std::chrono::nanoseconds>(config_.deadman).count()) {
      armed_.store(false, std::memory_order_release);
    }
  }
  for (const auto id : expired) {
    remove_locked(id);
  }
}

StatusSnapshot LeaseManager::status() const {
  StatusSnapshot snapshot;
  snapshot.active_session_id = active_control_id_.load(std::memory_order_acquire);
  snapshot.armed = armed_.load(std::memory_order_acquire);
  snapshot.emergency_stopped = emergency_stopped_.load(std::memory_order_acquire);
  snapshot.last_sequence = last_sequence_.load(std::memory_order_acquire);
  for (std::size_t i = 0; i < snapshot.last_channels.size(); ++i) {
    snapshot.last_channels[i] = last_channels_[i].load(std::memory_order_acquire);
  }
  snapshot.last_timestamp_ns = last_timestamp_ns_.load(std::memory_order_acquire);
  return snapshot;
}

std::uint32_t LeaseManager::lease_remaining_ms(const Session& session,
                                               TimePoint now) const {
  const auto remaining = session.expires_ns.load() - to_nanoseconds(now);
  if (remaining <= 0) {
    return 0;
  }
  const auto milliseconds = remaining / 1000000;
  return static_cast<std::uint32_t>(std::min<std::int64_t>(
      milliseconds, std::numeric_limits<std::uint32_t>::max()));
}

std::chrono::milliseconds LeaseManager::lease_duration(std::uint32_t lease_ms) const {
  const std::chrono::milliseconds duration =
      lease_ms == 0 ? config_.default_lease : std::chrono::milliseconds(lease_ms);
  if (duration.count() <= 0 || duration > config_.maximum_lease) {
    return std::chrono::milliseconds(0);
  }
  return duration;
}

Status LeaseManager::remove_locked(std::uint64_t session_id) {
  const auto current = std::atomic_load(&sessions_);
  const auto iterator = current->find(session_id);
  if (iterator == current->end()) {
    return Status::kNotFound;
  }
  iterator->second->active.store(false, std::memory_order_release);
  ++next_epoch_;
  if (iterator->second->kind == SessionKind::kControl &&
      active_control_id_.load() == session_id) {
    active_control_id_.store(0, std::memory_order_release);
    armed_.store(false, std::memory_order_release);
  }
  auto next = std::make_shared<SessionMap>(*current);
  next->erase(session_id);
  std::atomic_store(&sessions_, std::shared_ptr<const SessionMap>(next));
  return Status::kOk;
}

void LeaseManager::remove_expired_locked(TimePoint now) {
  const auto now_ns = to_nanoseconds(now);
  const auto current = std::atomic_load(&sessions_);
  std::vector<std::uint64_t> expired;
  for (const auto& [id, session] : *current) {
    if (now_ns >= session->expires_ns.load()) {
      expired.push_back(id);
    }
  }
  for (const auto id : expired) {
    remove_locked(id);
  }
}

}  // namespace s600
