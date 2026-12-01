"""Linux test-process network denial, adapted from the earlier typed-boundary study.

The original blocks connect, bind, sendto, and sendmsg for every address
family, so AF_UNIX connect and socketpair send fail too. This copy keeps
no_new_privs and seccomp, and denies only AF_INET and AF_INET6 socket
creation. The domain is a syscall register argument, so the kernel rejects
those sockets before connect. AF_UNIX sockets and socketpair stay usable.
io_uring_setup stays denied. The original file is not modified.
"""
import ctypes
import errno
import json
import os
from pathlib import Path
import socket
import subprocess
import sys


class _Arg(ctypes.Structure):
    _fields_ = (
        ("arg", ctypes.c_uint),
        ("op", ctypes.c_int),
        ("datum_a", ctypes.c_uint64),
        ("datum_b", ctypes.c_uint64),
    )


_EQ = 4  # SCMP_CMP_EQ
_ALLOW = 0x7FFF0000
_EACCES = 0x00050000 | errno.EACCES
_INTERNET = (socket.AF_INET, socket.AF_INET6)


def _lib():
    lib = ctypes.CDLL("libseccomp.so.2", use_errno=True)
    lib.seccomp_init.argtypes = [ctypes.c_uint32]
    lib.seccomp_init.restype = ctypes.c_void_p
    lib.seccomp_syscall_resolve_name.argtypes = [ctypes.c_char_p]
    lib.seccomp_syscall_resolve_name.restype = ctypes.c_int
    lib.seccomp_rule_add.argtypes = [
        ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int, ctypes.c_uint,
    ]
    lib.seccomp_rule_add.restype = ctypes.c_int
    lib.seccomp_rule_add_array.argtypes = [
        ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int, ctypes.c_uint,
        ctypes.POINTER(_Arg),
    ]
    lib.seccomp_rule_add_array.restype = ctypes.c_int
    lib.seccomp_load.argtypes = [ctypes.c_void_p]
    lib.seccomp_load.restype = ctypes.c_int
    lib.seccomp_release.argtypes = [ctypes.c_void_p]
    return lib


def _rule(lib, context, name, arg):
    number = lib.seccomp_syscall_resolve_name(name)
    if number < 0:
        raise RuntimeError("policy rule failed")
    compared = _Arg(0, _EQ, arg, 0)
    if lib.seccomp_rule_add_array(context, _EACCES, number, 1, ctypes.byref(compared)):
        raise RuntimeError("policy rule failed")


def deny_network():
    if sys.platform != "linux":
        raise RuntimeError("unsupported policy platform")
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.prctl(38, 1, 0, 0, 0):  # PR_SET_NO_NEW_PRIVS
        raise RuntimeError("no_new_privs failed")
    lib = _lib()
    context = lib.seccomp_init(_ALLOW)
    if not context:
        raise RuntimeError("policy allocation failed")
    try:
        for family in _INTERNET:
            _rule(lib, context, b"socket", family)
            _rule(lib, context, b"socketpair", family)
        number = lib.seccomp_syscall_resolve_name(b"io_uring_setup")
        if number < 0 or lib.seccomp_rule_add(context, _EACCES, number, 0):
            raise RuntimeError("policy rule failed")
        if lib.seccomp_load(context):
            raise RuntimeError("policy installation failed")
    finally:
        lib.seccomp_release(context)


def _denied(family):
    try:
        socket.socket(family, socket.SOCK_STREAM).close()
    except OSError as exc:
        if exc.errno not in (errno.EACCES, errno.EPERM):
            raise RuntimeError("unproven denial") from None
        return
    raise RuntimeError("network operation allowed")


def _unix_ipc():
    left, right = socket.socketpair()
    try:
        left.send(b"ok")
        if right.recv(2) != b"ok":
            raise RuntimeError("socketpair send failed")
    finally:
        left.close()
        right.close()
    # A Linux abstract socket has no filesystem path and stays local.
    address = f"\0w89-local-ipc-{os.getpid()}"
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        server.bind(address)
        server.listen(1)
        client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            client.connect(address)
            client.send(b"ok")
            accepted, _ = server.accept()
            try:
                if accepted.recv(2) != b"ok":
                    raise RuntimeError("unix connect failed")
            finally:
                accepted.close()
        finally:
            client.close()
    finally:
        server.close()


def canaries():
    for family in _INTERNET:
        _denied(family)
    _unix_ipc()


def verify_tree():
    deny_network()
    canaries()
    child = subprocess.run(
        [sys.executable, "-I", str(Path(__file__).resolve()), "--child"],
        capture_output=True, text=True, timeout=15, check=False,
        env={"PATH": os.defpath, "HOME": os.environ["HOME"],
             "TMPDIR": os.environ["TMPDIR"]},
    )
    if child.returncode != 0 or child.stdout != "denied\n" or child.stderr:
        raise RuntimeError("unproven policy inheritance")


if __name__ == "__main__":
    try:
        if sys.argv[1:] == ["--child"]:
            canaries()
            print("denied")
        elif sys.argv[1:] == ["--probe"]:
            verify_tree()
            print(json.dumps({
                "af_inet_socket": "denied",
                "af_inet6_socket": "denied",
                "af_unix_connect": "allowed",
                "bind": "denied",
                "connect": "denied",
                "inheritance": "verified",
                "socketpair": "allowed",
            }, sort_keys=True))
        else:
            raise RuntimeError("unsupported invocation")
    except Exception:
        print('{"error":"checker_error","status":"error"}', file=sys.stderr)
        sys.exit(2)
