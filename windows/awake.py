"""Keep Windows awake for the duration of a block; the display may still sleep."""
import ctypes
from contextlib import contextmanager

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001


@contextmanager
def awake():
    """Hold the request on this thread, which must stay alive inside the block."""
    set_state = ctypes.WinDLL("kernel32").SetThreadExecutionState
    set_state.argtypes = [ctypes.c_uint32]
    set_state.restype = ctypes.c_uint32
    previous = set_state(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)
    if not previous:
        raise OSError("SetThreadExecutionState failed")
    try:
        yield
    finally:
        set_state(previous | ES_CONTINUOUS)
