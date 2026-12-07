#pragma once

#include "s600/protocol.hpp"

#include <array>
#include <atomic>
#include <cstdint>

namespace s600 {

struct ActuatorSnapshot {
  std::uint64_t apply_count{0};
  std::uint64_t shadow_count{0};
  std::uint64_t failsafe_count{0};
  std::uint64_t last_sequence{0};
  Channels channels{};
};

class SimulatedActuatorSink {
 public:
  void apply(const ControlPacket& packet);
  void shadow(const ControlPacket& packet);
  void failsafe();
  ActuatorSnapshot snapshot() const;

 private:
  std::atomic<std::uint64_t> apply_count_{0};
  std::atomic<std::uint64_t> shadow_count_{0};
  std::atomic<std::uint64_t> failsafe_count_{0};
  std::atomic<std::uint64_t> last_sequence_{0};
  std::array<std::atomic<std::int16_t>, 4> channels_{};
};

}  // namespace s600
