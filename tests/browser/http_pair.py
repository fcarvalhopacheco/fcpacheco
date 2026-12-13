"""Optional port-free HTTP transport for restricted local validation.

Browser requests go over a socket pair to the same HTTP handler as TCP tests.
Only the transport differs. Never generate an answer or a figure here.
"""

import socket
from http.client import HTTPResponse
from urllib.parse import urlsplit


def dispatch(route, server):
    request = route.request
    url = urlsplit(request.url)
    path = url.path + ("?" + url.query if url.query else "")
    headers = {"Host": url.netloc, "Connection": "close"}
    if "referer" in request.headers:
        headers["Referer"] = request.headers["referer"]
    wire = [f"{request.method} {path} HTTP/1.1"] + [f"{k}: {v}" for k, v in headers.items()]
    with connection(server) as client:
        client.sendall(("\r\n".join(wire) + "\r\n\r\n").encode("ascii"))
        response = HTTPResponse(client, method=request.method)
        response.begin()
        mime = response.getheader("Content-Type", "application/octet-stream")
        extra = {}
        if response.getheader("Location"):
            extra["location"] = response.getheader("Location")
        route.fulfill(
            status=response.status,
            content_type=mime,
            headers=extra,
            body=response.read(),
        )


def connection(server):
    client, peer = socket.socketpair()
    server.process_request(peer, ("127.0.0.1", 0))
    return client
