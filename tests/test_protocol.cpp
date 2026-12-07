#include "s600/protocol.hpp"
#include "test_support.hpp"

#include <array>
#include <cstdint>

int main() {
  s600::ManagementRequest request;
  request.command = s600::ManagementCommand::kRenew;
  request.session_id = 0x0102030405060708ULL;
  request.target_session_id = 0x1112131415161718ULL;
  request.lease_ms = 0x21222324U;
  const auto encoded_request = s600::encode_management_request(request);
  CHECK(encoded_request.size() == 32);
  CHECK(encoded_request[0] == 0x53 && encoded_request[1] == 0x36);
  CHECK(encoded_request[8] == 0x01 && encoded_request[15] == 0x08);
  CHECK(encoded_request[24] == 0x21 && encoded_request[27] == 0x24);
  s600::ManagementRequest decoded_request;
  CHECK(s600::decode_management_request(encoded_request.data(), encoded_request.size(),
                                        decoded_request));
  CHECK(decoded_request.command == s600::ManagementCommand::kRenew);
  CHECK(decoded_request.session_id == request.session_id);
  CHECK(decoded_request.target_session_id == request.target_session_id);
  CHECK(decoded_request.lease_ms == request.lease_ms);
  auto malformed_request = encoded_request;
  malformed_request[28] = 1;
  CHECK(!s600::decode_management_request(malformed_request.data(), malformed_request.size(),
                                         decoded_request));
  malformed_request = encoded_request;
  malformed_request[6] = 0xff;
  CHECK(!s600::decode_management_request(malformed_request.data(), malformed_request.size(),
                                         decoded_request));
  CHECK(!s600::decode_management_request(encoded_request.data(), 31, decoded_request));

  s600::ManagementResponse response;
  response.status = s600::Status::kOk;
  response.session_id = 42;
  response.epoch = 9;
  response.lease_remaining_ms = 1000;
  response.flags = 3;
  response.session_key.fill(0x5a);
  response.active_session_id = 42;
  response.last_sequence = 99;
  response.last_channels = {-1, 2, -3, 4};
  response.last_timestamp_ns = 123456789;
  const auto encoded_response = s600::encode_management_response(response);
  CHECK(encoded_response.size() == 96);
  s600::ManagementResponse decoded_response;
  CHECK(s600::decode_management_response(encoded_response.data(), encoded_response.size(),
                                         decoded_response));
  CHECK(decoded_response.session_id == 42 && decoded_response.epoch == 9);
  CHECK(decoded_response.session_key == response.session_key);
  CHECK(decoded_response.last_channels == response.last_channels);
  CHECK(decoded_response.last_timestamp_ns == response.last_timestamp_ns);

  s600::SessionKey key{};
  for (std::size_t i = 0; i < key.size(); ++i) {
    key[i] = static_cast<std::uint8_t>(i);
  }
  s600::ControlPacket packet;
  packet.session_id = 0x0102030405060708ULL;
  packet.epoch = 7;
  packet.sequence = 11;
  packet.timestamp_ns = 123456789;
  packet.channels = {-1000, -1, 1, 1000};
  packet.flags = s600::kEchoRequest;
  const auto encoded = s600::encode_control_packet(packet, key);
  CHECK(encoded.bytes.size() == 68);
  CHECK(encoded.bytes[8] == 0x01 && encoded.bytes[15] == 0x08);
  CHECK(encoded.bytes[40] == 0xfc && encoded.bytes[41] == 0x18);
  CHECK(s600::verify_control_packet(encoded.bytes.data(), encoded.bytes.size(), key));
  s600::ControlPacket decoded_packet;
  CHECK(s600::decode_control_packet(encoded.bytes.data(), encoded.bytes.size(), decoded_packet));
  CHECK(decoded_packet.session_id == packet.session_id);
  CHECK(decoded_packet.epoch == packet.epoch && decoded_packet.sequence == packet.sequence);
  CHECK(decoded_packet.channels == packet.channels && decoded_packet.flags == packet.flags);
  auto tampered = encoded.bytes;
  tampered[42] ^= 1U;
  CHECK(!s600::verify_control_packet(tampered.data(), tampered.size(), key));
  tampered = encoded.bytes;
  tampered[50] = 1;
  CHECK(!s600::decode_control_packet(tampered.data(), tampered.size(), decoded_packet));
  auto wrong_key = key;
  wrong_key[0] ^= 1U;
  CHECK(!s600::verify_control_packet(encoded.bytes.data(), encoded.bytes.size(), wrong_key));

  s600::Role role;
  CHECK(s600::parse_role("observer", role) && role == s600::Role::kObserver);
  CHECK(s600::parse_role("developer", role) && role == s600::Role::kDeveloper);
  CHECK(s600::parse_role("controller", role) && role == s600::Role::kController);
  CHECK(s600::parse_role("supervisor", role) && role == s600::Role::kSupervisor);
  CHECK(s600::parse_role("admin", role) && role == s600::Role::kAdmin);
  CHECK(!s600::parse_role("root", role));
  return 0;
}
