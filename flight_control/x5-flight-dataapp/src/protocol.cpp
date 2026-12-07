#include "s600/protocol.hpp"

#include <openssl/crypto.h>
#include <openssl/evp.h>
#include <openssl/hmac.h>

#include <algorithm>
#include <cstring>

namespace s600 {
namespace {

void put_u16(std::uint8_t* output, std::uint16_t value) {
  output[0] = static_cast<std::uint8_t>(value >> 8U);
  output[1] = static_cast<std::uint8_t>(value);
}

void put_u32(std::uint8_t* output, std::uint32_t value) {
  for (std::size_t i = 0; i < 4; ++i) {
    output[i] = static_cast<std::uint8_t>(value >> ((3U - i) * 8U));
  }
}

void put_u64(std::uint8_t* output, std::uint64_t value) {
  for (std::size_t i = 0; i < 8; ++i) {
    output[i] = static_cast<std::uint8_t>(value >> ((7U - i) * 8U));
  }
}

std::uint16_t get_u16(const std::uint8_t* input) {
  return static_cast<std::uint16_t>((static_cast<std::uint16_t>(input[0]) << 8U) |
                                    static_cast<std::uint16_t>(input[1]));
}

std::uint32_t get_u32(const std::uint8_t* input) {
  std::uint32_t value = 0;
  for (std::size_t i = 0; i < 4; ++i) {
    value = (value << 8U) | input[i];
  }
  return value;
}

std::uint64_t get_u64(const std::uint8_t* input) {
  std::uint64_t value = 0;
  for (std::size_t i = 0; i < 8; ++i) {
    value = (value << 8U) | input[i];
  }
  return value;
}

std::array<std::uint8_t, kAuthenticationTagSize> authentication_tag(
    const std::uint8_t* data, std::size_t size, const SessionKey& key) {
  std::array<std::uint8_t, EVP_MAX_MD_SIZE> digest{};
  unsigned int digest_size = 0;
  HMAC(EVP_sha256(), key.data(), static_cast<int>(key.size()), data, size,
       digest.data(), &digest_size);
  std::array<std::uint8_t, kAuthenticationTagSize> tag{};
  std::copy_n(digest.begin(), tag.size(), tag.begin());
  return tag;
}

}  // namespace

std::array<std::uint8_t, kManagementRequestSize> encode_management_request(
    const ManagementRequest& request) {
  std::array<std::uint8_t, kManagementRequestSize> output{};
  put_u32(output.data(), kManagementMagic);
  put_u16(output.data() + 4, kProtocolVersion);
  put_u16(output.data() + 6, static_cast<std::uint16_t>(request.command));
  put_u64(output.data() + 8, request.session_id);
  put_u64(output.data() + 16, request.target_session_id);
  put_u32(output.data() + 24, request.lease_ms);
  return output;
}

bool decode_management_request(const std::uint8_t* data, std::size_t size,
                               ManagementRequest& request) {
  if (data == nullptr || size != kManagementRequestSize ||
      get_u32(data) != kManagementMagic || get_u16(data + 4) != kProtocolVersion ||
      get_u32(data + 28) != 0) {
    return false;
  }
  const auto command = static_cast<ManagementCommand>(get_u16(data + 6));
  if (command < ManagementCommand::kStatus ||
      command > ManagementCommand::kClearEmergencyStop) {
    return false;
  }
  request.command = command;
  request.session_id = get_u64(data + 8);
  request.target_session_id = get_u64(data + 16);
  request.lease_ms = get_u32(data + 24);
  return true;
}

std::array<std::uint8_t, kManagementResponseSize> encode_management_response(
    const ManagementResponse& response) {
  std::array<std::uint8_t, kManagementResponseSize> output{};
  put_u32(output.data(), kManagementMagic);
  put_u16(output.data() + 4, kProtocolVersion);
  put_u16(output.data() + 6, static_cast<std::uint16_t>(response.status));
  put_u64(output.data() + 8, response.session_id);
  put_u64(output.data() + 16, response.epoch);
  put_u32(output.data() + 24, response.lease_remaining_ms);
  put_u32(output.data() + 28, response.flags);
  std::copy(response.session_key.begin(), response.session_key.end(), output.begin() + 32);
  put_u64(output.data() + 64, response.active_session_id);
  put_u64(output.data() + 72, response.last_sequence);
  for (std::size_t i = 0; i < response.last_channels.size(); ++i) {
    put_u16(output.data() + 80 + i * 2,
            static_cast<std::uint16_t>(response.last_channels[i]));
  }
  put_u64(output.data() + 88, static_cast<std::uint64_t>(response.last_timestamp_ns));
  return output;
}

bool decode_management_response(const std::uint8_t* data, std::size_t size,
                                ManagementResponse& response) {
  if (data == nullptr || size != kManagementResponseSize ||
      get_u32(data) != kManagementMagic || get_u16(data + 4) != kProtocolVersion) {
    return false;
  }
  const auto status = static_cast<Status>(get_u16(data + 6));
  if (status > Status::kInternal) {
    return false;
  }
  response.status = status;
  response.session_id = get_u64(data + 8);
  response.epoch = get_u64(data + 16);
  response.lease_remaining_ms = get_u32(data + 24);
  response.flags = get_u32(data + 28);
  std::copy_n(data + 32, response.session_key.size(), response.session_key.begin());
  response.active_session_id = get_u64(data + 64);
  response.last_sequence = get_u64(data + 72);
  for (std::size_t i = 0; i < response.last_channels.size(); ++i) {
    response.last_channels[i] = static_cast<std::int16_t>(get_u16(data + 80 + i * 2));
  }
  response.last_timestamp_ns = static_cast<std::int64_t>(get_u64(data + 88));
  return true;
}

WireControlPacket encode_control_packet(const ControlPacket& packet,
                                        const SessionKey& key) {
  WireControlPacket output{};
  output.packet = packet;
  put_u32(output.bytes.data(), kControlMagic);
  put_u16(output.bytes.data() + 4, kProtocolVersion);
  put_u16(output.bytes.data() + 6, 1);
  put_u64(output.bytes.data() + 8, packet.session_id);
  put_u64(output.bytes.data() + 16, packet.epoch);
  put_u64(output.bytes.data() + 24, packet.sequence);
  put_u64(output.bytes.data() + 32, static_cast<std::uint64_t>(packet.timestamp_ns));
  for (std::size_t i = 0; i < packet.channels.size(); ++i) {
    put_u16(output.bytes.data() + 40 + i * 2,
            static_cast<std::uint16_t>(packet.channels[i]));
  }
  put_u16(output.bytes.data() + 48, packet.flags);
  const auto tag = authentication_tag(output.bytes.data(), 52, key);
  std::copy(tag.begin(), tag.end(), output.bytes.begin() + 52);
  return output;
}

bool decode_control_packet(const std::uint8_t* data, std::size_t size,
                           ControlPacket& packet) {
  if (data == nullptr || size != kControlPacketSize || get_u32(data) != kControlMagic ||
      get_u16(data + 4) != kProtocolVersion || get_u16(data + 6) != 1 ||
      get_u16(data + 50) != 0) {
    return false;
  }
  packet.session_id = get_u64(data + 8);
  packet.epoch = get_u64(data + 16);
  packet.sequence = get_u64(data + 24);
  packet.timestamp_ns = static_cast<std::int64_t>(get_u64(data + 32));
  for (std::size_t i = 0; i < packet.channels.size(); ++i) {
    packet.channels[i] = static_cast<std::int16_t>(get_u16(data + 40 + i * 2));
  }
  packet.flags = get_u16(data + 48);
  return true;
}

bool verify_control_packet(const std::uint8_t* data, std::size_t size,
                           const SessionKey& key) {
  if (data == nullptr || size != kControlPacketSize) {
    return false;
  }
  const auto expected = authentication_tag(data, 52, key);
  return CRYPTO_memcmp(expected.data(), data + 52, expected.size()) == 0;
}

std::string_view status_name(Status status) {
  switch (status) {
    case Status::kOk:
      return "ok";
    case Status::kDenied:
      return "denied";
    case Status::kBusy:
      return "busy";
    case Status::kNotFound:
      return "not_found";
    case Status::kExpired:
      return "expired";
    case Status::kBadRequest:
      return "bad_request";
    case Status::kInternal:
      return "internal";
  }
  return "unknown";
}

bool parse_role(std::string_view value, Role& role) {
  if (value == "observer") {
    role = Role::kObserver;
  } else if (value == "developer") {
    role = Role::kDeveloper;
  } else if (value == "controller") {
    role = Role::kController;
  } else if (value == "supervisor") {
    role = Role::kSupervisor;
  } else if (value == "admin") {
    role = Role::kAdmin;
  } else {
    return false;
  }
  return true;
}

std::string_view role_name(Role role) {
  switch (role) {
    case Role::kObserver:
      return "observer";
    case Role::kDeveloper:
      return "developer";
    case Role::kController:
      return "controller";
    case Role::kSupervisor:
      return "supervisor";
    case Role::kAdmin:
      return "admin";
  }
  return "unknown";
}

std::int64_t realtime_nanoseconds() {
  return std::chrono::duration_cast<std::chrono::nanoseconds>(
             std::chrono::system_clock::now().time_since_epoch())
      .count();
}

}  // namespace s600
