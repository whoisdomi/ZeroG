"""Blocking playback stream into StarPilot's private music server, through the libpulse-simple it ships."""
import ctypes as C
from pathlib import Path

UNSET = 0xffffffff
PLAYBACK = 1
S16LE = 3


class SampleSpec(C.Structure):
  _fields_ = [('format', C.c_int), ('rate', C.c_uint32), ('channels', C.c_uint8)]


class BufferAttr(C.Structure):
  _fields_ = [(name, C.c_uint32) for name in ('maxlength', 'tlength', 'prebuf', 'minreq', 'fragsize')]


def load(folder):
  """LD_LIBRARY_PATH only counts before a process starts, so load what libpulse-simple needs by path first."""
  library = Path(folder) / 'libpulse-simple.so.0'
  if not library.is_file():
    return C.CDLL(library.name)
  waiting = [path for path in sorted(Path(folder).glob('*.so*')) if not path.name.startswith(('libpulsecore', 'libprotocol', 'libalsa-util'))]
  while waiting:
    left = []
    for path in waiting:
      try:
        C.CDLL(str(path), mode=C.RTLD_GLOBAL)
      except OSError:
        left.append(path)
    if len(left) == len(waiting):
      break
    waiting = left
  return C.CDLL(str(library))


class PulseWriter:
  def __init__(self, lib, server, buffer):
    self.lib = lib
    lib.pa_simple_new.argtypes = [C.c_char_p, C.c_char_p, C.c_int, C.c_char_p, C.c_char_p,
                                  C.POINTER(SampleSpec), C.c_void_p, C.POINTER(BufferAttr), C.POINTER(C.c_int)]
    lib.pa_simple_new.restype = C.c_void_p
    lib.pa_simple_write.argtypes = [C.c_void_p, C.c_void_p, C.c_size_t, C.POINTER(C.c_int)]
    lib.pa_simple_write.restype = C.c_int
    lib.pa_simple_free.argtypes = [C.c_void_p]
    lib.pa_simple_free.restype = None
    error = C.c_int()
    # No sink name: the server has exactly one sink, and its name changes while the speaker is away.
    self.stream = lib.pa_simple_new(server.encode(), b'ZeroG', PLAYBACK, None, b'Engine Sounds', C.byref(SampleSpec(S16LE, 48000, 1)),
                                    None, C.byref(BufferAttr(*buffer, UNSET)), C.byref(error))
    if not self.stream:
      raise RuntimeError(f'Audio output unavailable ({error.value})')

  def write(self, data):
    error = C.c_int()
    if self.lib.pa_simple_write(self.stream, data, len(data), C.byref(error)) < 0:
      raise RuntimeError(f'Audio output closed ({error.value})')

  def close(self):
    self.lib.pa_simple_free(self.stream)
