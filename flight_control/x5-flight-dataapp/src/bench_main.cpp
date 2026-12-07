#include "s600/client.hpp"

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <fstream>
#include <iostream>
#include <stdexcept>
#include <string>
#include <thread>
#include <vector>

namespace {

struct Options {
  s600::ClientConfig client;
  std::string certificate_directory;
  std::string identity{"controller"};
  std::string output;
  std::uint64_t count{1000};
  std::uint32_t period_us{1000};
  std::uint32_t timeout_ms{100};
  std::uint32_t budget_us{0};
  bool hard_deadline{false};
};

std::uint16_t parse_port(const std::string& value) {
  const auto parsed = std::stoul(value);
  if (parsed == 0 || parsed > 65535) {
    throw std::runtime_error("invalid port");
  }
  return static_cast<std::uint16_t>(parsed);
}

Options parse_options(int argc, char** argv) {
  Options options;
  for (int i = 1; i < argc; ++i) {
    const std::string argument = argv[i];
    const auto value = [&]() -> std::string {
      if (++i >= argc) {
        throw std::runtime_error("missing value for " + argument);
      }
      return argv[i];
    };
    if (argument == "--local") {
      options.client.local_mode = true;
    } else if (argument == "--socket") {
      options.client.unix_socket_path = value();
    } else if (argument == "--host") {
      options.client.host = value();
    } else if (argument == "--management-port") {
      options.client.management_port = parse_port(value());
    } else if (argument == "--udp-port") {
      options.client.udp_port = parse_port(value());
    } else if (argument == "--certs") {
      options.certificate_directory = value();
    } else if (argument == "--identity") {
      options.identity = value();
    } else if (argument == "--output") {
      options.output = value();
    } else if (argument == "--count") {
      options.count = std::stoull(value());
    } else if (argument == "--period-us") {
      options.period_us = std::stoul(value());
    } else if (argument == "--timeout-ms") {
      options.timeout_ms = std::stoul(value());
    } else if (argument == "--budget-us") {
      options.budget_us = std::stoul(value());
    } else if (argument == "--hard-deadline") {
      options.hard_deadline = true;
    } else {
      throw std::runtime_error("unknown argument: " + argument);
    }
  }
  if (options.count == 0 || options.period_us == 0 || options.timeout_ms == 0) {
    throw std::runtime_error("count, period, and timeout must be positive");
  }
  if (!options.client.local_mode) {
    options.client.tls.ca = options.certificate_directory + "/ca.crt";
    options.client.tls.certificate =
        options.certificate_directory + "/" + options.identity + ".crt";
    options.client.tls.key = options.certificate_directory + "/" + options.identity + ".key";
  }
  return options;
}

double percentile(const std::vector<std::uint64_t>& sorted, double quantile) {
  if (sorted.empty()) {
    return 0.0;
  }
  const auto rank = static_cast<std::size_t>(std::ceil(quantile * sorted.size()));
  return static_cast<double>(sorted[std::max<std::size_t>(rank, 1) - 1]) / 1000.0;
}

void write_raw_samples(const std::string& path, const std::vector<std::uint64_t>& samples) {
  std::ofstream output(path, std::ios::binary | std::ios::trunc);
  if (!output) {
    throw std::runtime_error("cannot write raw benchmark samples");
  }
  for (const auto sample : samples) {
    std::array<std::uint8_t, 8> bytes{};
    for (std::size_t i = 0; i < bytes.size(); ++i) {
      bytes[i] = static_cast<std::uint8_t>(sample >> (i * 8U));
    }
    output.write(reinterpret_cast<const char*>(bytes.data()), bytes.size());
  }
  if (!output) {
    throw std::runtime_error("failed while writing raw benchmark samples");
  }
}

}  // namespace

int main(int argc, char** argv) {
  try {
    auto options = parse_options(argc, argv);
    if (!options.client.local_mode && options.certificate_directory.empty()) {
      options.client.local_mode = true;
    }
    s600::ControlClient client(options.client);
    s600::ManagementRequest request;
    request.command = s600::ManagementCommand::kRequestControl;
    request.lease_ms = 10000;
    auto response = client.request(request);
    if (response.status != s600::Status::kOk) {
      throw std::runtime_error("could not acquire control lease");
    }
    const auto session_id = response.session_id;
    const auto epoch = response.epoch;
    const auto key = response.session_key;
    request = {};
    request.command = s600::ManagementCommand::kArm;
    request.session_id = session_id;
    if (client.request(request).status != s600::Status::kOk) {
      throw std::runtime_error("could not arm simulated output");
    }

    std::atomic<bool> renewal_failed{false};
    std::jthread renewal_worker([&](std::stop_token stop) {
      while (!stop.stop_requested()) {
        for (int i = 0; i < 40 && !stop.stop_requested(); ++i) {
          std::this_thread::sleep_for(std::chrono::milliseconds(50));
        }
        if (stop.stop_requested()) {
          break;
        }
        s600::ManagementRequest renew;
        renew.command = s600::ManagementCommand::kRenew;
        renew.session_id = session_id;
        renew.lease_ms = 10000;
        try {
          if (client.request(renew).status != s600::Status::kOk) {
            renewal_failed.store(true);
          }
        } catch (...) {
          renewal_failed.store(true);
        }
      }
    });

    std::vector<std::uint64_t> samples;
    samples.reserve(options.count);
    std::uint64_t lost = 0;
    std::uint64_t deadline_misses = 0;
    const auto period = std::chrono::microseconds(options.period_us);
    const auto started = std::chrono::steady_clock::now();
    auto next_send = started;
    for (std::uint64_t i = 0; i < options.count; ++i) {
      std::this_thread::sleep_until(next_send);
      next_send += period;
      s600::ControlPacket packet;
      packet.session_id = session_id;
      packet.epoch = epoch;
      packet.sequence = i + 1;
      packet.timestamp_ns = s600::realtime_nanoseconds();
      packet.channels = {0, 0, 0, static_cast<std::int16_t>(i % 1001)};
      packet.flags = s600::kEchoRequest;
      const auto sent_at = client.send_command(packet, key);
      const auto received_at = client.receive_echo(
          session_id, packet.sequence, key, std::chrono::milliseconds(options.timeout_ms));
      if (!received_at) {
        ++lost;
        ++deadline_misses;
        continue;
      }
      const auto latency = static_cast<std::uint64_t>(*received_at - sent_at);
      samples.push_back(latency);
      if (options.budget_us > 0 && latency > static_cast<std::uint64_t>(options.budget_us) * 1000) {
        ++deadline_misses;
      }
    }
    renewal_worker.request_stop();
    renewal_worker.join();
    const auto elapsed = std::chrono::duration<double>(std::chrono::steady_clock::now() - started);

    request = {};
    request.command = s600::ManagementCommand::kRelease;
    request.session_id = session_id;
    client.request(request);

    auto sorted = samples;
    std::sort(sorted.begin(), sorted.end());
    const auto p9999 = percentile(sorted, 0.9999);
    const auto maximum = percentile(sorted, 1.0);
    bool passed = lost == 0 && !renewal_failed.load();
    if (options.budget_us > 0) {
      passed = passed && (options.hard_deadline ? maximum : p9999) < options.budget_us;
      if (options.hard_deadline) {
        passed = passed && deadline_misses == 0;
      }
    }
    const std::string raw_path = options.output.empty() ? "" : options.output + ".bin";
    if (!raw_path.empty()) {
      write_raw_samples(raw_path, samples);
    }
    const auto json = std::string{"{"} +
                      "\"schema_version\":1,\"hardware_qualified\":false," +
                      "\"measurement\":\"same_client_monotonic_rtt\",\"transport\":\"" +
                      (options.client.local_mode ? "unix_socket_udp_loopback" : "mtls_tcp_udp") +
                      "\",\"host\":\"" +
                      options.client.host + "\",\"packet_size\":" +
                      std::to_string(s600::kControlPacketSize) + ",\"period_us\":" +
                      std::to_string(options.period_us) + ",\"sent\":" +
                      std::to_string(options.count) + ",\"received\":" +
                      std::to_string(samples.size()) + ",\"lost\":" + std::to_string(lost) +
                      ",\"deadline_misses\":" + std::to_string(deadline_misses) +
                      ",\"renewal_failed\":" + (renewal_failed.load() ? "true" : "false") +
                      ",\"elapsed_s\":" + std::to_string(elapsed.count()) +
                      ",\"rtt_us\":{\"p50\":" + std::to_string(percentile(sorted, 0.5)) +
                      ",\"p99\":" + std::to_string(percentile(sorted, 0.99)) +
                      ",\"p99_9\":" + std::to_string(percentile(sorted, 0.999)) +
                      ",\"p99_99\":" + std::to_string(p9999) +
                      ",\"max\":" + std::to_string(maximum) + "}" +
                      ",\"budget_us\":" + std::to_string(options.budget_us) +
                      ",\"hard_deadline\":" + (options.hard_deadline ? "true" : "false") +
                      ",\"raw_samples_file\":\"" + raw_path +
                      "\",\"raw_samples_encoding\":\"little_endian_u64_nanoseconds\"," +
                      "\"passed\":" + (passed ? "true" : "false") + "}";
    std::cout << json << '\n';
    if (!options.output.empty()) {
      std::ofstream output(options.output, std::ios::trunc);
      output << json << '\n';
      if (!output) {
        throw std::runtime_error("cannot write benchmark report");
      }
    }
    return passed ? 0 : 2;
  } catch (const std::exception& error) {
    std::cerr << "s600_bench: " << error.what() << '\n';
    return 1;
  }
}
