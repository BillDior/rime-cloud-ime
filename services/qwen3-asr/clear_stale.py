#!/usr/bin/env python3
"""Forced SSH command on the relay host. Ignore SSH_ORIGINAL_COMMAND."""
import os
from pathlib import Path
import socket
import stat
import sys

SOCKET = Path("/run/rime-voice/upstream.sock")


def clear_stale(path):
    try:
        original = path.lstat()
    except FileNotFoundError:
        return 0
    if not stat.S_ISSOCK(original.st_mode) or original.st_uid != os.getuid():
        return 2
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as probe:
        probe.settimeout(2)
        try:
            probe.connect(str(path))
        except ConnectionRefusedError:
            # Do not unlink a replacement listener while another attempt starts.
            try:
                current = path.lstat()
                if not os.path.samestat(original, current):
                    return 2
                path.unlink()
            except FileNotFoundError:
                pass
            return 0
        except FileNotFoundError:
            return 0
        except OSError:
            return 2
        return 3  # Listener is active.


if __name__ == "__main__":
    sys.exit(clear_stale(SOCKET))
