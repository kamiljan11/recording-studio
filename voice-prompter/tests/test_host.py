"""DNS rebinding guard: the server answers only requests addressed to 127.0.0.1 / localhost on its own port."""
import http.client
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

from voice_prompter import store
from voice_prompter.server import Prompter, make_handler


class HostHeaderTest(unittest.TestCase):
    def setUp(self):
        state = Prompter(store.Script("tajny tekst skryptu", "t", ""))
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(state, 0, Path(tempfile.mkdtemp())))
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def request(self, method: str, path: str, host: str | None, body: bytes | None = None) -> tuple[int, bytes]:
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        conn.putrequest(method, path, skip_host=True)
        if host is not None:
            conn.putheader("Host", host)
        conn.putheader("Content-Length", str(len(body or b"")))
        conn.endheaders(body)
        r = conn.getresponse()
        data = r.read()
        conn.close()
        return r.status, data

    def test_loopback_names_on_own_port_are_served(self):
        for host in (f"127.0.0.1:{self.port}", f"localhost:{self.port}"):
            with self.subTest(host=host):
                status, body = self.request("GET", "/state", host)
                self.assertEqual(status, 200)
                self.assertIn(b"tajny", body)

    def test_rebound_or_missing_host_gets_nothing(self):
        for host in (f"evil.example:{self.port}", "evil.example", f"127.0.0.1:{self.port + 1}", "localhost", None):
            for path in ("/state", "/scripts", "/"):
                with self.subTest(host=host, path=path):
                    status, body = self.request("GET", path, host)
                    self.assertEqual(status, 421)
                    self.assertNotIn(b"tajny", body)

    def test_post_from_rebound_host_is_refused(self):
        status, _ = self.request("POST", "/control", "evil.example", b'{"action": "set", "value": 1}')
        self.assertEqual(status, 421)


if __name__ == "__main__":
    unittest.main()
