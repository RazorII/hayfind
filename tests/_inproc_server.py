"""_inproc_server.py: client.request answered by a server in this process, over a socket pair.

    with inproc_server() as srv:        # srv: the hayfind.server.Server that answers
        ...                             # the command line's requests reach srv.handle

client.ensure_server is replaced for the duration by one that hands the client one end of a socket pair and lets
a thread serve the other end with Server.handle. So a request goes through the real client.request, the real
peer check (the pair's other end is this process: the server's own user, the owner) and the real dispatch,
without a listening socket, a spawned process or the venv. LAST_PATH reads "direct", as for a server the client
spawned itself.

stdlib only; runs on /usr/bin/python3 3.9 and the venv.
"""
from __future__ import annotations

import contextlib
import socket
import threading
from unittest import mock


@contextlib.contextmanager
def inproc_server(mode="bind"):
    from hayfind import client, server
    srv = server.Server(mode, None, None, 600, 5, 0, 0)
    threads = []

    def serve(conn):
        try:
            srv.handle(conn)
        finally:
            conn.close()

    def ensure_server(timeout_s=150, spawn=True):
        a, b = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
        t = threading.Thread(target=serve, args=(b,))
        t.daemon = True
        t.start()
        threads.append(t)
        client.LAST_PATH = "direct"
        return a

    with mock.patch.object(client, "ensure_server", ensure_server):
        try:
            yield srv
        finally:
            for t in threads:
                t.join(10)
            if srv.gpu is not None:                      # a test that let it take the (temp) GPU lock
                srv.gpu.release()
                srv.gpu = None
