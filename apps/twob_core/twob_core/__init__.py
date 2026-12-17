__version__ = "0.0.1"

# G54: from here on this process sends live messages on the channel of 2B, see live.py
from twob_core.live import use_own_channel as _use_own_channel  # noqa: E402

_use_own_channel()
