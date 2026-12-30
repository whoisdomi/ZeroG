"""Gas pedal travel for cars whose CAN message is known. Every other car uses acceleration instead."""
STALE_NS = 200_000_000
DISAGREE_NS = 1_000_000_000
PRESSED = 0.05
HYUNDAI_CANFD, HYUNDAI_EV = 'CANFD', 'EV'


def _ford(data):
  return ((data[0] & 0x3) << 8 | data[1]) * 0.1 / 100.0


def _hyundai_ev(data):
  return data[5] / 254.0    # highest value seen at full travel on the Ioniq 6


def signal(cp):
  """(address, length, decoder) for this car, or None."""
  if cp.brand == 'ford':
    return 0x204, 8, _ford
  if cp.brand == 'hyundai':
    from opendbc.car.hyundai.values import HyundaiFlags
    if cp.flags & HyundaiFlags.CANFD and cp.flags & HyundaiFlags.EV:
      return 0x35, 32, _hyundai_ev
  return None


class Pedal:
  def __init__(self, address, length, decode):
    self.address, self.length, self.decode = address, length, decode
    self.bus = None
    self.travel = 0.0
    self.stamp = 0
    self.disagree = 0
    self.trusted = True

  def update(self, packets):
    """Whether these packets had the pedal in them."""
    found = False
    for stamp, frames in packets:
      for address, data, bus in frames:
        # Buses from 128 up are echoes of frames the comma sent.
        if address != self.address or bus >= 128 or len(data) != self.length or self.bus not in (None, bus):
          continue
        self.bus = bus
        self.travel, self.stamp = min(max(self.decode(data), 0.0), 1.0), stamp
        found = True
    return found

  def read(self, now, gas_pressed):
    """Travel 0..1, or 0 to use acceleration. A reading that contradicts the car's own pedal state is dropped for good."""
    if not self.trusted or not 0 <= now - self.stamp <= STALE_NS:
      self.disagree = 0
      return 0.0
    if self.travel > PRESSED and not gas_pressed:
      self.disagree = self.disagree or now
      if now - self.disagree > DISAGREE_NS:
        self.trusted = False
        return 0.0
    else:
      self.disagree = 0
    return self.travel

  @property
  def working(self):
    return self.trusted and self.stamp > 0
