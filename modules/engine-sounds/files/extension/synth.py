"""Output format shared by every sound layer."""
import numpy as np

SAMPLE_RATE = 48000


def to_pcm(samples: np.ndarray) -> bytes:
  return (samples * 32767.0).astype('<i2').tobytes()
