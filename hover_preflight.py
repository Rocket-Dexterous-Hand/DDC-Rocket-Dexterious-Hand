"""Exercise the indoor hover sequence offline, without opening a flight link."""

from dataclasses import dataclass
from enum import Enum, auto
from math import isfinite


class Stage(Enum):
    READY = auto()
    CLIMB = auto()
    HOVER = auto()
    LAND = auto()
    COMPLETE = auto()
    FAILED = auto()


@dataclass(frozen=True)
class Sample:
    elapsed: float
    height_m: float
    horizontal_error_m: float
    vertical_speed_m_s: float
    navigation_ok: bool
    landed: bool
    armed: bool


@dataclass
class HoverCheck:
    stage: Stage = Stage.READY
    stable_since: float | None = None
    last_elapsed: float = -1

    def update(self, sample):
        if not isfinite(sample.elapsed) or sample.elapsed <= self.last_elapsed:
            raise ValueError('Samples must have strictly increasing finite timestamps')
        stale = self.last_elapsed >= 0 and sample.elapsed - self.last_elapsed > 2
        self.last_elapsed = sample.elapsed
        ok = not stale and sample.navigation_ok and all(isfinite(v) for v in (
            sample.height_m, sample.horizontal_error_m, sample.vertical_speed_m_s
        ))

        if self.stage is Stage.READY:
            if sample.landed and not sample.armed and ok:
                self.stage = Stage.CLIMB
            else:
                self.stage = Stage.FAILED
        elif self.stage is Stage.LAND:
            if sample.landed and not sample.armed:
                self.stage = Stage.COMPLETE
            elif not sample.armed:
                self.stage = Stage.FAILED
        elif self.stage in (Stage.CLIMB, Stage.HOVER):
            if not ok or sample.elapsed >= 60:
                self.stage = Stage.LAND if sample.armed else Stage.FAILED
            elif not sample.armed and self.stage is Stage.HOVER:
                self.stage = Stage.FAILED
            else:
                self.check_hover(sample)
        return self.stage

    def check_hover(self, sample):
        stable = (sample.armed and not sample.landed
                  and abs(sample.height_m - 1.) <= .1
                  and 0 <= sample.horizontal_error_m <= .2
                  and abs(sample.vertical_speed_m_s) <= .1)
        if not stable:
            self.stable_since = None
            self.stage = Stage.CLIMB
            return
        if self.stable_since is None:
            self.stable_since = sample.elapsed
        stable_duration = sample.elapsed - self.stable_since
        if stable_duration >= 32:
            self.stage = Stage.LAND
        elif stable_duration >= 2:
            self.stage = Stage.HOVER


def self_test():
    def sample(t, height=1., *, good=True, landed=False, armed=True):
        return Sample(t, height, 0., 0., good, landed, armed)

    mission = HoverCheck()
    assert mission.update(sample(0, .145, landed=True, armed=False)) is Stage.CLIMB
    assert mission.update(sample(1, .5)) is Stage.CLIMB
    assert mission.update(sample(2)) is Stage.CLIMB
    assert mission.update(sample(4)) is Stage.HOVER
    for t in range(5, 20):
        assert mission.update(sample(t)) is Stage.HOVER
    assert mission.update(sample(20, .8)) is Stage.CLIMB
    for t in range(21, 53):
        mission.update(sample(t))
    assert mission.stage is Stage.HOVER
    assert mission.update(sample(53)) is Stage.LAND
    assert mission.update(sample(54, .145)) is Stage.LAND
    assert mission.update(sample(55, .145, landed=True)) is Stage.LAND
    assert mission.update(sample(65, .145, landed=True, armed=False)) is Stage.COMPLETE

    fault = HoverCheck()
    assert fault.update(sample(0, .145, landed=True, armed=False)) is Stage.CLIMB
    assert fault.update(sample(1, good=False)) is Stage.LAND
    assert fault.update(sample(2, .145, armed=False)) is Stage.FAILED
    stale = HoverCheck()
    assert stale.update(sample(0, .145, landed=True, armed=False)) is Stage.CLIMB
    assert stale.update(sample(3)) is Stage.LAND
    assert HoverCheck().update(sample(0, good=False, armed=False)) is Stage.FAILED
    print('PASS: 30-second stable hover, timing reset, navigation loss, confirmed landing and automatic disarm')


if __name__ == '__main__':
    self_test()
