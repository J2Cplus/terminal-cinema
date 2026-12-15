"""Regression tests for the audited EOF experiment using real socketpair transport."""
import argparse
from contextlib import contextmanager
import socket
import subprocess
from pathlib import Path
from types import SimpleNamespace

from clock_matrix import load


class Process:
    def __init__(self, exited):
        self.exited = exited
        self.waits = []

    def wait(self, timeout):
        self.waits.append(timeout)
        if not self.exited:
            raise subprocess.TimeoutExpired('mpv', timeout)
        return 0


def make_audio(module, conn, exited=False):
    a = module.Audio.__new__(module.Audio)
    a.sock = conn
    a.proc = Process(exited)
    a.next_clock_query = 0.
    a.pos = 5.
    a.buf = b''
    a.eof_at = None
    a.ipc_ended = False
    return a


@contextmanager
def connected():
    client, peer = socket.socketpair()
    with client, peer:
        yield client, peer


def tests(module):
    module.time = SimpleNamespace(monotonic=lambda: 10.)
    with connected() as (client, peer):
        a = make_audio(module, client)
        peer.sendall(b'{"event":"end-file","reason":"eof"}\n')
        peer.close()  # get_property send races closure with unread end-file event.
        assert a.poll() == 5.
        assert a.eof_at == 10. and a.ipc_ended and a.proc.waits == []
        assert a.poll() == 5.
        assert a.proc.waits == []
        module.time.monotonic = lambda: 13.001
        try:
            a.poll()
        except ValueError as exc:
            assert 'did not exit after end of file' in str(exc)
        else:
            raise AssertionError('Natural EOF process watchdog did not fire')
    print('PASS natural end-file survives buffered EOF and waits asynchronously; watchdog bounded')
    with connected() as (client, peer):
        a = make_audio(module, client, exited=True)
        peer.close()
        assert a.poll() == 5.
        assert a.eof_at is None and a.ipc_ended and a.proc.waits == [.25]
    print('PASS unannounced closure with already exited process')
    for reason in (None, 'error'):
        with connected() as (client, peer):
            a = make_audio(module, client)
            if reason is not None:
                peer.sendall(b'{"event":"end-file","reason":"error"}\n')
            peer.close()
            try:
                a.poll()
            except ValueError as exc:
                assert 'while mpv was running' in str(exc)
            else:
                raise AssertionError('Unannounced or error closure was hidden')
    print('PASS unexpected and error closures remain failures')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    tests(load(parser.parse_args().source/'prerender_v59.py'))
