import http.client
import importlib.util
import io
import json
import pathlib
import tempfile
import threading
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1] / "companion"
spec = importlib.util.spec_from_file_location("companion", ROOT / "desktop_sync.py")
app = importlib.util.module_from_spec(spec)
spec.loader.exec_module(app)


class BridgeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = app.ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        app.JOBS.clear()
        while not app.TASKS.empty():
            app.TASKS.get_nowait()
        self.nonce = "a" * 32

    def request(
        self,
        path,
        payload=None,
        origin=app.ORIGIN,
        host="127.0.0.1:8768",
        content="application/json",
    ):
        c = http.client.HTTPConnection("127.0.0.1", self.server.server_port)
        headers = {"Host": host, "Origin": origin, "Content-Type": content}
        c.request(
            "POST" if payload is not None else "GET",
            path,
            json.dumps(payload) if payload is not None else None,
            headers,
        )
        r = c.getresponse()
        result = r.status, r.read(), dict(r.getheaders())
        c.close()
        return result

    def test_cross_origin_and_rebinding_rejected(self):
        body = {"nonce": self.nonce, "parent": next(iter(app.ALLOWED_PARENTS))}
        for kwargs in [
            {"origin": "https://evil.example"},
            {"host": "evil.example:8768"},
            {"content": "text/plain"},
        ]:
            self.assertEqual(self.request("/start", body, **kwargs)[0], 403)
        self.assertFalse(app.JOBS)

    def test_health_cors_only_for_allowed_parent(self):
        self.assertNotIn(
            "Access-Control-Allow-Origin",
            self.request("/health", origin="https://evil.example")[2],
        )
        self.assertEqual(
            self.request("/health", origin="http://127.0.0.1:8766")[2][
                "Access-Control-Allow-Origin"
            ],
            "http://127.0.0.1:8766",
        )

    def test_job_idempotency_cancel_and_private_result_cleanup(self):
        body = {"nonce": self.nonce, "parent": "http://127.0.0.1:8766"}
        self.assertEqual(self.request("/start", body)[0], 200)
        self.assertEqual(self.request("/start", body)[0], 200)
        self.assertEqual(app.TASKS.qsize(), 1)
        other = {**body, "nonce": "b" * 32}
        self.assertEqual(self.request("/start", other)[0], 409)
        self.assertEqual(self.request("/status", other)[0], 404)
        app.JOBS[self.nonce]["payload"] = {"courses": []}
        self.request("/ack", body)
        self.assertNotIn("payload", app.JOBS[self.nonce])
        self.request("/cancel", body)
        self.assertTrue(app.JOBS[self.nonce]["cancelled"])

    def test_invalid_parent_and_nonce_do_not_start_browser(self):
        self.assertEqual(
            self.request(
                "/start", {"nonce": self.nonce, "parent": "https://evil.example"}
            )[0],
            403,
        )
        self.assertEqual(
            self.request(
                "/start", {"nonce": "../bad", "parent": "http://127.0.0.1:8766"}
            )[0],
            400,
        )
        self.assertFalse(app.JOBS)

    def test_cloud_publish_signs_the_exact_course_payload(self):
        payload = {
            "format": "xjtu-general-sync",
            "complete": True,
            "courses": [{"id": "CORE1[01]"}],
        }
        with tempfile.TemporaryDirectory() as directory:
            key = pathlib.Path(directory) / "key"
            key.write_text("a" * 64, encoding="utf-8")

            def open_request(outgoing, timeout):
                self.assertEqual(timeout, 20)
                headers = {
                    name.lower(): value for name, value in outgoing.header_items()
                }
                timestamp = headers["x-sync-timestamp"]
                expected = app.hmac.new(
                    b"a" * 64,
                    timestamp.encode("ascii") + b"." + outgoing.data,
                    app.hashlib.sha256,
                ).hexdigest()
                self.assertEqual(headers["x-sync-signature"], expected)
                return io.BytesIO(b'{"published":true}')

            with (
                mock.patch.object(app, "CLOUD_SYNC_KEY", key),
                mock.patch.object(app.urllib.request, "urlopen", open_request),
            ):
                self.assertTrue(app.publish_cloud_snapshot(payload))


if __name__ == "__main__":
    unittest.main()
