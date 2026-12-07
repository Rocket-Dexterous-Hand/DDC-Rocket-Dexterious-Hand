#pragma once

#include <array>
#include <chrono>
#include <cstddef>
#include <cstdint>
#include <string>
#include <string_view>

namespace s600 {

inline constexpr std::uint32_t kManagementMagic = 0x53364d47;
inline constexpr std::uint32_t kControlMagic = 0x53363030;
inline constexpr std::uint16_t kProtocolVersion = 1;
inline constexpr std::size_t kManagementRequestSize = 32;
inline constexpr std::size_t kManagementResponseSize = 96;
inline constexpr std::size_t kControlPacketSize = 68;
inline constexpr std::size_t kAuthenticationTagSize = 16;
inline constexpr std::size_t kSessionKeySize = 32;
inline constexpr std::uint16_t kEchoRequest = 1;

using SessionKey = std::array<std::uint8_t, kSessionKeySize>;
using Channels = std::array<std::int16_t, 4>;

enum class Role : std::uint8_t {
  kObserver,
  kDeveloper,
  kController,
  kSupervisor,
  kAdmin,
};

enum class SessionKind : std::uint8_t {
  kControl,
  kShadow,
};

enum class ManagementCommand : std::uint16_t {
  kStatus = 1,
  kRequestControl = 2,
  kRequestShadow = 3,
  kRenew = 4,
  kRelease = 5,
  kArm = 6,
  kDisarm = 7,
  kRevoke = 8,
  kEmergencyStop = 9,
  kClearEmergencyStop = 10,
};

enum class Status : std::uint16_t {
  kOk = 0,
  kDenied = 1,
  kBusy = 2,
  kNotFound = 3,
  kExpired = 4,
  kBadRequest = 5,
  kInternal = 6,
};

struct ManagementRequest {
  ManagementCommand command{ManagementCommand::kStatus};
  std::uint64_t session_id{0};
  std::uint64_t target_session_id{0};
  std::uint32_t lease_ms{0};
};

struct ManagementResponse {
  Status status{Status::kInternal};
  std::uint64_t session_id{0};
  std::uint64_t epoch{0};
  std::uint32_t lease_remaining_ms{0};
  std::uint32_t flags{0};
  SessionKey session_key{};
  std::uint64_t active_session_id{0};
  std::uint64_t last_sequence{0};
  Channels last_channels{};
  std::int64_t last_timestamp_ns{0};
};

struct ControlPacket {
  std::uint64_t session_id{0};
  std::uint64_t epoch{0};
  std::uint64_t sequence{0};
  std::int64_t timestamp_ns{0};
  Channels channels{};
  std::uint16_t flags{0};
};

struct WireControlPacket {
  ControlPacket packet;
  std::array<std::uint8_t, kControlPacketSize> bytes{};
};

std::array<std::uint8_t, kManagementRequestSize> encode_management_request(
    const ManagementRequest& request);
bool decode_management_request(const std::uint8_t* data, std::size_t size,
                               ManagementRequest& request);
std::array<std::uint8_t, kManagementResponseSize> encode_management_response(
    const ManagementResponse& response);
bool decode_management_response(const std::uint8_t* data, std::size_t size,
                                ManagementResponse& response);

WireControlPacket encode_control_packet(const ControlPacket& packet,
                                        const SessionKey& key);
bool decode_control_packet(const std::uint8_t* data, std::size_t size,
                           ControlPacket& packet);
bool verify_control_packet(const std::uint8_t* data, std::size_t size,
                           const SessionKey& key);

std::string_view status_name(Status status);
bool parse_role(std::string_view value, Role& role);
std::string_view role_name(Role role);
std::int64_t realtime_nanoseconds();

}  // namespace s600
