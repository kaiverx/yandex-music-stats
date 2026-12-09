"""Discover the Windows PC and accept authenticated uploads over local HTTPS."""

import argparse
import hmac
import ipaddress
import json
import os
from pathlib import Path
import socket
import ssl
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


PORT = 8765
DISCOVER = b"MUSICSTATS_DISCOVER_V1"
API = "http://127.0.0.1:8000"
LAN = Path(os.environ["LOCALAPPDATA"]) / "MusicStats" / "lan"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("interface", type=ipaddress.IPv4Interface)
    args = parser.parse_args()
    interface = args.interface
    address = str(interface.ip)
    config = json.loads((LAN / "identity.json").read_text(encoding="utf-8-sig"))
    authorization = "Bearer " + config["token"]

    class UploadHandler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(8)

        def allowed(self):
            if ipaddress.IPv4Address(self.client_address[0]) not in interface.network:
                self.send_error(403)
                return False
            supplied = self.headers.get("Authorization", "").encode("utf-8")
            if not hmac.compare_digest(supplied, authorization.encode("utf-8")):
                self.send_error(401)
                return False
            return True

        def do_GET(self):
            if self.allowed():
                if self.path == "/health":
                    self.forward(Request(API + "/health"))
                else:
                    self.send_error(404)

        def do_POST(self):
            if not self.allowed():
                return
            if self.path != "/api/v1/events":
                self.send_error(404)
                return
            size = self.headers.get("Content-Length", "")
            if not size.isascii() or not size.isdecimal() or len(size) > 5 or not 0 < int(size) <= 65_536:
                self.send_error(413)
                return
            self.forward(Request(API + self.path, self.rfile.read(int(size)),
                                 {"Content-Type": "application/json"}))

        def forward(self, request):
            try:
                with urlopen(request, timeout=5) as response:
                    result = response.read()
                    status = response.status
            except HTTPError as error:
                with error:
                    result = error.read()
                    status = error.code
            except (URLError, TimeoutError):
                self.send_error(503)
                return
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(result)))
            self.end_headers()
            self.wfile.write(result)

    class UploadServer(ThreadingHTTPServer):
        allow_reuse_address = False

        def process_request_thread(self, connection, client):
            # Run the TLS handshake in the worker so one slow phone cannot block accepts.
            with connection:
                connection.settimeout(5)
                try:
                    secured = tls.wrap_socket(connection, server_side=True)
                except (OSError, ssl.SSLError):
                    return
                super().process_request_thread(secured, client)

    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.minimum_version = ssl.TLSVersion.TLSv1_2
    tls.load_cert_chain(LAN / "pc.crt", LAN / "pc.key")
    response = ("MUSICSTATS_PC_V1 " + config["fingerprint"] + " " + address).encode("ascii")
    with UploadServer((address, PORT), UploadHandler) as server, socket.socket(
        socket.AF_INET, socket.SOCK_DGRAM
    ) as discovery:
        discovery.bind(("", PORT))

        def discover():
            while True:
                packet, client = discovery.recvfrom(256)
                if packet == DISCOVER and ipaddress.IPv4Address(client[0]) in interface.network:
                    discovery.sendto(response, client)

        Thread(target=discover, daemon=True).start()
        print(f"MusicStats LAN ready on {address}:{PORT}", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
