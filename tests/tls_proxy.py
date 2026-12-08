# tls_proxy.py: stand in for the nginx device port of a Bao Fleet server
#
# Copyright (c) 2026 Armstrong Subero
# SPDX-License-Identifier: Apache-2.0

import http.client
import socket
import ssl
import sys
import threading
from urllib.parse import quote

CA, PORT, UP, SECRET = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4]

ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
ctx.minimum_version = ssl.TLSVersion.TLSv1_2

ctx.load_cert_chain(CA + "/device.crt", CA + "/device.key")
ctx.load_verify_locations(CA + "/client_ca.crt")

ctx.verify_mode = ssl.CERT_OPTIONAL

ctx.set_ciphers("ECDHE-ECDSA-AES128-GCM-SHA256:ECDHE-ECDSA-AES256-GCM-SHA384")

def answer(conn, status, body, ctype="text/plain"):
    head = "HTTP/1.1 %s\r\nContent-Type: %s\r\nContent-Length: %d\r\nConnection: close\r\n\r\n" % (
        status, ctype, len(body))

    conn.sendall(head.encode() + body)


def serve(raw, addr):
    try:
        conn = ctx.wrap_socket(raw, server_side=True)
    except (ssl.SSLError, OSError):
        raw.close()

        return

    try:
        conn.settimeout(10)

        data = b""

        while b"\r\n\r\n" not in data and len(data) < 16384:
            got = conn.recv(4096)

            if not got:
                return

            data += got

        head, _, body = data.partition(b"\r\n\r\n")
        lines = head.decode("latin1").split("\r\n")
        method, path, _ = lines[0].split(" ", 2)
        headers = {}

        for line in lines[1:]:
            k, _, v = line.partition(":")
            headers[k.strip().lower()] = v.strip()

        need = int(headers.get("content-length", "0"))

        if need > 8192:
            answer(conn, "413 Too Large", b"too large\n")

            return

        while len(body) < need:
            got = conn.recv(4096)

            if not got:
                return

            body += got

        der = conn.getpeercert(binary_form=True)

        if not path.startswith("/device/v1/"):
            answer(conn, "404 Not Found", b"not found\n")

            return

        out = {"Host": headers.get("host", "localhost"), "X-Real-IP": addr[0],
               "X-Fleet-Proxy": SECRET, "Content-Type": headers.get("content-type", "text/plain")}

        if path != "/device/v1/enroll":
            if not der:
                answer(conn, "403 Forbidden", b"client certificate required\n")

                return

            out["X-Client-Verify"] = "SUCCESS"
            out["X-Client-Cert"] = quote(ssl.DER_cert_to_PEM_cert(der))

        up = http.client.HTTPConnection("127.0.0.1", UP, timeout=20)

        up.request(method, path, body=body, headers=out)

        r = up.getresponse()
        payload = r.read()

        answer(conn, "%d %s" % (r.status, r.reason), payload,
               r.getheader("Content-Type", "text/plain"))

        up.close()
    except (ssl.SSLError, OSError, ValueError):
        pass
    finally:
        try:
            conn.close()
        except OSError:
            pass


srv = socket.socket()

srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
srv.bind(("127.0.0.1", PORT))
srv.listen(16)

while True:
    c, a = srv.accept()

    threading.Thread(target=serve, args=(c, a), daemon=True).start()
