#include "s600/lease_manager.hpp"
#include "test_support.hpp"

#include <chrono>

namespace {

s600::ControlPacket packet_for(const std::shared_ptr<s600::Session>& session,
                               std::uint64_t sequence) {
  s600::ControlPacket packet;
  packet.session_id = session->id;
  packet.epoch = session->epoch;
  packet.sequence = sequence;
  packet.channels = {1, 2, 3, 4};
  return packet;
}

}  // namespace

int main() {
  using namespace std::chrono_literals;
  s600::LeaseManager::Config config;
  config.default_lease = 100ms;
  config.maximum_lease = 500ms;
  config.deadman = 30ms;
  s600::LeaseManager manager(config);
  const s600::TimePoint start{1s};

  CHECK(manager.request("observer", s600::Role::kObserver, s600::SessionKind::kControl,
                        100, start).status == s600::Status::kDenied);
  CHECK(manager.request("admin", s600::Role::kAdmin, s600::SessionKind::kShadow, 100,
                        start).status == s600::Status::kDenied);
  auto shadow = manager.request("developer", s600::Role::kDeveloper,
                                s600::SessionKind::kShadow, 100, start);
  CHECK(shadow.status == s600::Status::kOk && shadow.session != nullptr);
  auto control = manager.request("controller", s600::Role::kController,
                                 s600::SessionKind::kControl, 100, start);
  CHECK(control.status == s600::Status::kOk && control.session != nullptr);
  CHECK(manager.request("controller2", s600::Role::kController,
                        s600::SessionKind::kControl, 100, start)
            .status == s600::Status::kBusy);
  CHECK(manager.request("controller", s600::Role::kController,
                        s600::SessionKind::kControl, 501, start)
            .status == s600::Status::kBadRequest);

  auto first = packet_for(control.session, 1);
  CHECK(manager.validate_command(control.session, first, start) == s600::CommandResult::kDenied);
  CHECK(manager.arm("other", control.session->id, start) == s600::Status::kDenied);
  CHECK(manager.arm("controller", control.session->id, start) == s600::Status::kOk);
  CHECK(manager.validate_command(control.session, first, start) ==
        s600::CommandResult::kAcceptedControl);
  CHECK(manager.validate_command(control.session, first, start) == s600::CommandResult::kReplay);
  CHECK(manager.status().last_sequence == 1);
  CHECK(manager.status().last_channels == first.channels);

  auto out_of_range = packet_for(control.session, 2);
  out_of_range.channels[0] = 1001;
  CHECK(manager.validate_command(control.session, out_of_range, start) ==
        s600::CommandResult::kOutOfRange);
  auto shadow_packet = packet_for(shadow.session, 1);
  CHECK(manager.validate_command(shadow.session, shadow_packet, start) ==
        s600::CommandResult::kAcceptedShadow);
  CHECK(manager.validate_command(shadow.session, shadow_packet, start) ==
        s600::CommandResult::kReplay);
  CHECK(manager.status().last_sequence == 1);

  CHECK(manager.disarm("controller", s600::Role::kController, control.session->id) ==
        s600::Status::kOk);
  CHECK(manager.validate_command(control.session, packet_for(control.session, 2), start) ==
        s600::CommandResult::kDenied);
  CHECK(manager.arm("controller", control.session->id, start) == s600::Status::kOk);
  CHECK(manager.emergency_stop(s600::Role::kAdmin) == s600::Status::kDenied);
  CHECK(manager.emergency_stop(s600::Role::kSupervisor) == s600::Status::kOk);
  CHECK(manager.validate_command(control.session, packet_for(control.session, 2), start) ==
        s600::CommandResult::kDenied);
  CHECK(manager.clear_emergency_stop(s600::Role::kSupervisor) == s600::Status::kOk);
  CHECK(!manager.status().armed);
  CHECK(manager.arm("controller", control.session->id, start) == s600::Status::kOk);

  CHECK(manager.renew("other", control.session->id, 100, start) == s600::Status::kDenied);
  CHECK(manager.renew("controller", control.session->id, 501, start) ==
        s600::Status::kBadRequest);
  CHECK(manager.renew("controller", control.session->id, 100, start) == s600::Status::kOk);
  const auto old_epoch = control.session->epoch;
  CHECK(manager.revoke(s600::Role::kController, control.session->id) == s600::Status::kDenied);
  CHECK(manager.revoke(s600::Role::kAdmin, control.session->id) == s600::Status::kOk);
  CHECK(manager.status().active_session_id == 0 && !manager.status().armed);
  CHECK(manager.validate_command(control.session, packet_for(control.session, 2), start) ==
        s600::CommandResult::kDenied);

  auto replacement = manager.request("controller", s600::Role::kController,
                                     s600::SessionKind::kControl, 200, start);
  CHECK(replacement.status == s600::Status::kOk);
  CHECK(replacement.session->epoch > old_epoch);
  CHECK(replacement.session->id != control.session->id);
  CHECK(manager.arm("controller", replacement.session->id, start) == s600::Status::kOk);
  manager.check_timeouts(start + 31ms);
  CHECK(!manager.status().armed);
  CHECK(manager.status().active_session_id == replacement.session->id);
  CHECK(manager.renew("controller", replacement.session->id, 200, start + 31ms) ==
        s600::Status::kOk);
  CHECK(manager.renew("developer", shadow.session->id, 400, start + 31ms) ==
        s600::Status::kOk);
  CHECK(!manager.status().armed);
  CHECK(manager.validate_command(replacement.session, packet_for(replacement.session, 1),
                                 start + 31ms) == s600::CommandResult::kDenied);
  CHECK(manager.arm("controller", replacement.session->id, start + 31ms) == s600::Status::kOk);
  CHECK(manager.validate_command(replacement.session, packet_for(replacement.session, 1),
                                 start + 32ms) == s600::CommandResult::kAcceptedControl);
  manager.check_timeouts(start + 233ms);
  CHECK(manager.status().active_session_id == 0);
  CHECK(manager.validate_command(replacement.session, packet_for(replacement.session, 2),
                                 start + 233ms) != s600::CommandResult::kAcceptedControl);

  CHECK(manager.release("wrong", shadow.session->id) == s600::Status::kDenied);
  CHECK(manager.release("developer", shadow.session->id) == s600::Status::kOk);
  CHECK(manager.find_session(shadow.session->id) == nullptr);
  return 0;
}
