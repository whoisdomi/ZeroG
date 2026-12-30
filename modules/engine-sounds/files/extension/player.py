"""Engine sound for the car speakers. The comma's own speaker is untouched, and the engine goes quiet during alerts."""
import math
import os
import time
import wave

from . import garage
from .loops import BUNDLED_ROOT, BankError, LoopSynth, load_bank
from .model import EngineModel
from .profiles import get
from .synth import SAMPLE_RATE, to_pcm

BLOCK_SECONDS = 0.04
MODEL_STEPS = 2
FRAMES = int(SAMPLE_RATE * BLOCK_SECONDS)
BLOCK_BYTES = FRAMES * 2
# 240 ms maximum, 80 ms target, start immediately, one block per request.
BUFFER = (BLOCK_BYTES * 6, BLOCK_BYTES * 2, 0, BLOCK_BYTES)
FADE_SECONDS = 0.08
CHOICE_SECONDS = 1.0
REPORT_SECONDS = 30.0
FIRST_REPORT_SECONDS = 5.0
ALERT_BLOCKS = 3
LOST_NS = 500_000_000
RETRY_SECONDS = 1.0
CORES = (4, 5)    # fast cores use less CPU time; 6 is the camera's and 7 the driving model's


def bank(name, root=None):
  """The loops for an engine, or the starter's if its download is missing or damaged."""
  if not garage.missing(name, root):
    try:
      return name, load_bank((root or garage.ROOT) / name)
    except (BankError, OSError, EOFError, wave.Error):
      pass
  return garage.STARTER, load_bank(BUNDLED_ROOT / garage.STARTER)


class Engine:
  """Car state in, PCM blocks out."""

  def __init__(self, name, root=None, rest=None):
    self.name, loops = bank(name, root)
    self.profile = get(self.name)
    self.model = EngineModel(self.profile)
    self.synth = LoopSynth(self.profile, loops, rest=rest)
    self.volume = 0.0

  def block(self, pedal, speed, accel, in_gear, volume):
    self.volume = volume + (self.volume - volume) * math.exp(-BLOCK_SECONDS / FADE_SECONDS)
    for _ in range(MODEL_STEPS):
      rpm, load = self.model.update(BLOCK_SECONDS / MODEL_STEPS, pedal, speed, accel, in_gear)
    return to_pcm(self.synth.render(rpm, load, FRAMES, self.volume))


class Car:
  """Live state from StarPilot's messages. Reads only the newest ones, which costs far less than a SubMaster."""

  def __init__(self, follow_pedal, governor):
    governor.room(0.25)
    import capnp  # noqa: F401
    governor.room(0.65)
    from openpilot.cereal import messaging
    governor.room(0.3)
    from opendbc.car.structs import car
    governor.room(0.25)
    from openpilot.common.params import Params
    from . import pedal
    self.messaging = messaging
    self.state = messaging.sub_sock('carState', conflate=True)
    self.alerts = messaging.sub_sock('selfdriveState', conflate=True)
    self.parked = (car.CarState.GearShifter.park, car.CarState.GearShifter.neutral)
    self.quiet = car.CarControl.HUDControl.AudibleAlert.none
    self.live = (0.0, 0.0, False)
    self.gas = self.alert = self.valid = False
    self.seen = self.blocks = 0
    self.pedal = self.can = None
    if follow_pedal:
      # Absent until StarPilot has identified the car.
      while not (raw := Params().get('CarParams')):
        governor.sleep(1.0)
      governor.room(0.5)
      with car.CarParams.from_bytes(raw) as cp:
        known = pedal.signal(cp)
      if known:
        from openpilot.selfdrive.pandad import can_capnp_to_list
        self.parse = can_capnp_to_list
        self.pedal = pedal.Pedal(*known)
        self.can = messaging.sub_sock('can', conflate=False)

  def drop_pedal(self):
    self.pedal = self.can = None

  def latest(self, socket):
    raw = socket.receive(non_blocking=True)
    return self.messaging.log_from_bytes(raw) if raw else None

  def update(self):
    """(pedal, speed, acceleration, in gear, audible)"""
    now = time.monotonic_ns()
    if event := self.latest(self.state):
      state = event.carState
      self.live = state.vEgo, state.aEgo, state.gearShifter not in self.parked
      self.gas, self.valid, self.seen = state.gasPressed, state.canValid and not state.canTimeout, now
    if self.blocks % ALERT_BLOCKS == 0 and (event := self.latest(self.alerts)):
      self.alert = event.selfdriveState.alertSound != self.quiet
    self.blocks += 1
    travel = 0.0
    if self.pedal is not None:
      raw = self.messaging.drain_sock_raw(self.can)
      # A car may send its pedal at half the rate of the packets.
      for packet in raw[:-3:-1]:
        if self.pedal.update(self.parse([packet])):
          break
      travel = self.pedal.read(now, self.gas)
    return travel, *self.live, self.valid and now - self.seen < LOST_NS and not self.alert

  @property
  def follows_pedal(self):
    return self.pedal is not None and self.pedal.working


def server():
  """A function that opens the music server's output, or raises while it is not running."""
  from openpilot.starpilot.soloist import backend
  from openpilot.starpilot.soloist.paths import Layout
  from .pulse_client import PulseWriter, load
  socket = backend.runtime_paths(Layout.default())['socket']
  lib = None

  def connect():
    nonlocal lib
    if not socket.exists():
      raise RuntimeError('music server is not running')
    lib = lib or load(backend.SERVER_ROOT / 'lib')
    return PulseWriter(lib, f'unix:{socket}', BUFFER)
  return connect


class Player:
  def __init__(self, car, connect, governor, root=None):
    self.car, self.connect, self.governor, self.root = car, connect, governor, root
    self.choice = garage.choice(root)
    self.engine = self.load(self.choice['engine'])
    self.writer = None
    self.state = 'Waiting for the car speakers'
    self.pauses = 0
    self.busiest = 0.0
    self.choice_at = self.report_at = 0.0
    governor.settle()

  def load(self, name):
    self.governor.room(0.2)
    return Engine(name, self.root, self.governor.room)

  def report(self, now):
    self.report_at = now + REPORT_SECONDS
    self.busiest = max(self.busiest, self.governor.percent())
    garage.write('drive.json', {'engine': self.engine.name, 'state': self.state, 'pedal': self.car.follows_pedal,
                                'cpu': round(self.busiest, 1), 'pauses': self.pauses}, self.root)

  def refresh(self, now):
    self.choice_at = now + CHOICE_SECONDS
    chosen = garage.choice(self.root)
    if chosen['engine'] != self.choice['engine']:
      self.engine = self.load(chosen['engine'])
      self.governor.settle()
    self.choice = chosen

  def open(self, now):
    try:
      self.writer = self.connect()
    except (OSError, RuntimeError):
      if now >= self.report_at:
        self.report(now)
      return False
    # Fade back in after a dropped output instead of resuming with a click.
    self.engine.volume = 0.0
    self.state = 'Playing'
    self.governor.percent()
    self.report_at = now + FIRST_REPORT_SECONDS
    return True

  def close(self):
    writer, self.writer = self.writer, None
    self.state = 'Waiting for the car speakers'
    if writer is not None:
      writer.close()

  def step(self, now):
    """Play one block. Returns how long to wait before the next; writing already paces playback."""
    if now >= self.choice_at:
      self.refresh(now)
    if self.writer is None and not self.open(now):
      return RETRY_SECONDS
    if self.governor.update() < 0.0:
      if self.car.pedal is not None:
        self.car.drop_pedal()
      self.pauses += 1
      self.governor.settle()
    if now >= self.report_at:
      self.report(now)
    *live, audible = self.car.update()
    try:
      self.writer.write(self.engine.block(*live, self.choice['volume'] / 100.0 if audible else 0.0))
    except RuntimeError:
      self.close()
      return RETRY_SECONDS / 10
    return 0.0


def run(follow_pedal, governor):
  try:
    os.sched_setaffinity(0, CORES)
  except (AttributeError, OSError):
    pass
  car = Car(follow_pedal, governor)
  governor.room(0.2)
  player = Player(car, server(), governor)
  while True:
    wait = player.step(time.monotonic())
    if wait:
      time.sleep(wait)
