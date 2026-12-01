"""Block outbound networking in the pytest parent as well as every lab child."""
import sys
from pathlib import Path

Path(__file__).resolve().parents[1].joinpath(".runs").mkdir(exist_ok=True)


def block_network(event, args):
    if event in {"socket.connect", "socket.getaddrinfo", "socket.sendto", "socket.bind"}:
        raise PermissionError("network disabled in pytest")


sys.addaudithook(block_network)
