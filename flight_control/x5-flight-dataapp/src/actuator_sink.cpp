#include "s600/actuator_sink.hpp"

namespace s600 {

void SimulatedActuatorSink::apply(const ControlPacket& packet) {
  last_sequence_.store(packet.sequence, std::memory_order_release);
  for (std::size_t i = 0; i < packet.channels.size(); ++i) {
    channels_[i].store(packet.channels[i], std::memory_order_release);
  }
  apply_count_.fetch_add(1, std::memory_order_relaxed);
}

void SimulatedActuatorSink::shadow(const ControlPacket& packet) {
  (void)packet;
  shadow_count_.fetch_add(1, std::memory_order_relaxed);
}

void SimulatedActuatorSink::failsafe() {
  for (auto& channel : channels_) {
    channel.store(0, std::memory_order_release);
  }
  failsafe_count_.fetch_add(1, std::memory_order_relaxed);
}

ActuatorSnapshot SimulatedActuatorSink::snapshot() const {
  ActuatorSnapshot snapshot;
  snapshot.apply_count = apply_count_.load(std::memory_order_relaxed);
  snapshot.shadow_count = shadow_count_.load(std::memory_order_relaxed);
  snapshot.failsafe_count = failsafe_count_.load(std::memory_order_relaxed);
  snapshot.last_sequence = last_sequence_.load(std::memory_order_acquire);
  for (std::size_t i = 0; i < snapshot.channels.size(); ++i) {
    snapshot.channels[i] = channels_[i].load(std::memory_order_acquire);
  }
  return snapshot;
}

}  // namespace s600
