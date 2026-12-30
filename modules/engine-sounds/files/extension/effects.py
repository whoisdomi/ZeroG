"""Sound layers mixed over a profile's engine voice."""
from __future__ import annotations

from .pops import Pops
from .profiles import Profile
from .turbo import Turbo


def layers(profile: Profile, sample_rate: int, rest=None) -> list:
  out: list = []
  if profile.pops:
    out.append(Pops(profile.pops, profile.idle_rpm, profile.redline_rpm, sample_rate, burble=profile.burble,
                    pitch=profile.pop_pitch, rest=rest))
  if profile.turbo:
    if rest:
      rest(0.5)
    out.append(Turbo(profile.turbo, profile.idle_rpm, profile.redline_rpm, sample_rate))
  return out
