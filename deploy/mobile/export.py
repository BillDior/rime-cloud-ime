"""Forced SSH command. No arguments or input are consumed."""
import shutil
import socket
import sys

with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
    sock.settimeout(90)
    sock.connect("/var/lib/rime-export/backup.sock")
    with sock.makefile("rb") as stream:
        shutil.copyfileobj(stream, sys.stdout.buffer)
