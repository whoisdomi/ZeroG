"""ZeroG stops a job for the rest of the drive once it averages over 10% of a core for ten seconds. Stay below that."""
import time
from collections import deque

RATE = 0.085      # share of one core
RESERVE = 0.1     # seconds of CPU that can be spent at once
WINDOW = 10.5
WINDOW_CPU = 0.9  # seconds of CPU in any window


class Governor:
  def __init__(self, clock=time.monotonic, cpu=time.process_time, sleep=time.sleep):
    self.clock, self.cpu, self.sleep = clock, cpu, sleep
    self.credit = RESERVE
    self.now, self.used = clock(), cpu()
    self.started = self.now, self.used
    self.marks = deque([self.started])

  def update(self):
    now, used = self.clock(), self.cpu()
    self.credit = min(self.credit + (now - self.now) * RATE, RESERVE) - (used - self.used)
    self.now, self.used = now, used
    return self.credit

  def settle(self):
    """Wait until work already done is paid for."""
    while self.update() < RESERVE / 2:
      self.sleep(min(max((RESERVE / 2 - self.credit) / RATE, 0.01), 1.0))

  def room(self, cost):
    """Wait until a step that cannot be split, using up to this many seconds of CPU, fits in the window."""
    while True:
      self.update()
      self.marks.append((self.now, self.used))
      while self.marks[1][0] <= self.now - WINDOW:
        self.marks.popleft()
      if self.used - self.marks[0][1] + cost <= WINDOW_CPU:
        return
      self.sleep(0.25)

  def percent(self):
    """Average since the last call."""
    self.update()
    before, self.started = self.started, (self.now, self.used)
    return 100 * (self.used - before[1]) / max(self.now - before[0], 0.1)
