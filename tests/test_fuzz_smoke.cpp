#include "s600/protocol.hpp"
#include "test_support.hpp"

#include <array>
#include <cstdint>
#include <random>

int main() {
  std::mt19937_64 random(600);
  s600::SessionKey key{};
  for (std::size_t length = 0; length <= 128; ++length) {
    for (int iteration = 0; iteration < 500; ++iteration) {
      std::array<std::uint8_t, 128> data{};
      for (std::size_t i = 0; i < length; ++i) {
        data[i] = static_cast<std::uint8_t>(random());
      }
      s600::ManagementRequest request;
      s600::ManagementResponse response;
      s600::ControlPacket packet;
      CHECK(!s600::decode_management_request(data.data(), length, request) ||
            length == s600::kManagementRequestSize);
      CHECK(!s600::decode_management_response(data.data(), length, response) ||
            length == s600::kManagementResponseSize);
      CHECK(!s600::decode_control_packet(data.data(), length, packet) ||
            length == s600::kControlPacketSize);
      CHECK(!s600::verify_control_packet(data.data(), length, key) ||
            length == s600::kControlPacketSize);
    }
  }
  return 0;
}
