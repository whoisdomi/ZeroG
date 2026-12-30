"""ZeroG stops a job for the rest of the drive once it averages over 10% of a core for ten seconds. Stay below that."""
import time

RATE = 0.085      # share of one core
RESERVE = 0.1     # seconds of CPU that can be spent at once


class Governor:
  def __init__(self, clock=time.monotonic, cpu=time.process_time, sleep=time.sleep):
    self.clock, self.cpu, self.sleep = clock, cpu, sleep
    self.credit = RESERVE
    self.now, self.used = clock(), cpu()
    self.started = self.now, self.used

  def update(self):
    now, used = self.clock(), self.cpu()
    self.credit = min(self.credit + (now - self.now) * RATE, RESERVE) - (used - self.used)
    self.now, self.used = now, used
    return self.credit

  def settle(self):
    """Wait until work already done is paid for."""
    while self.update() < RESERVE / 2:
      self.sleep(min(max((RESERVE / 2 - self.credit) / RATE, 0.01), 1.0))

  def percent(self):
    """Average since the last call."""
    self.update()
    before, self.started = self.started, (self.now, self.used)
    return 100 * (self.used - before[1]) / max(self.now - before[0], 0.1)
