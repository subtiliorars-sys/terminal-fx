import hashlib
import hmac
import importlib.util
import json
import pathlib
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import HTTPServer
from types import ModuleType
from typing import Any


REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
WEBHOOK_PATH = REPO_ROOT / "webhook_receiver.py"


def load_webhook_module() -> Any:
    spec = importlib.util.spec_from_file_location("webhook_receiver", WEBHOOK_PATH)
    assert spec is not None and spec.loader is not None
    module: ModuleType = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def make_signature(payload: bytes, secret: str, ts: int | None = None) -> str:
    timestamp = int(time.time()) if ts is None else ts
    signed_payload = f"{timestamp}.{payload.decode('utf-8')}".encode("utf-8")
    digest = hmac.new(secret.encode("utf-8"), signed_payload, hashlib.sha256).hexdigest()
    return f"t={timestamp},v1={digest}"


class TestWebhookReceiver(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory(prefix="termfx-webhook-test-")
        self.addCleanup(self.tmpdir.cleanup)
        self.sales_log = pathlib.Path(self.tmpdir.name) / "sales.json"
        self.m = load_webhook_module()
        self.m.SALES_LOG = str(self.sales_log)
        self.m.WEBHOOK_SECRET = "whsec_unit_test_secret"
        self.m.SIGNING_SECRET = "signing_unit_test_secret"
        self.server = HTTPServer(("127.0.0.1", 0), self.m.WebhookHandler)
        self.port = self.server.server_port
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.thread.join(timeout=2)
        self.server.server_close()

    def _post_event(self, payload_obj: dict, secret: str | None = "default", sig_header: str | None = None):
        raw = json.dumps(payload_obj).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if sig_header is not None:
            headers["Stripe-Signature"] = sig_header
        elif secret is not None:
            use_secret = self.m.WEBHOOK_SECRET if secret == "default" else secret
            headers["Stripe-Signature"] = make_signature(raw, use_secret)
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/webhook",
            data=raw,
            headers=headers,
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, resp.read().decode("utf-8")
        except urllib.error.HTTPError as err:
            try:
                return err.code, err.read().decode("utf-8")
            finally:
                err.close()

    def _read_sales(self):
        if not self.sales_log.exists():
            return []
        return json.loads(self.sales_log.read_text(encoding="utf-8"))

    def test_verify_signature_handles_malformed_timestamp_without_raising(self):
        self.assertFalse(
            self.m.verify_signature(b'{"id":"evt_1"}', "t=not-an-int,v1=deadbeef", "secret")
        )

    def test_missing_webhook_secret_fails_closed(self):
        self.m.WEBHOOK_SECRET = ""
        event = {
            "id": "evt_unconfigured_1",
            "type": "checkout.session.completed",
            "data": {
                "object": {
                    "id": "cs_1",
                    "payment_status": "paid",
                    "customer_details": {"email": "buyer@example.com", "name": "Buyer"},
                    "metadata": {"item_id": "ars"},
                }
            },
        }
        status, _ = self._post_event(event, secret=None)
        self.assertGreaterEqual(status, 400)
        self.assertEqual(self._read_sales(), [])

    def test_unpaid_checkout_session_is_not_fulfilled(self):
        event = {
            "id": "evt_unpaid_1",
            "type": "checkout.session.completed",
            "data": {
                "object": {
                    "id": "cs_unpaid_1",
                    "payment_status": "unpaid",
                    "customer_details": {"email": "buyer@example.com", "name": "Buyer"},
                    "line_items": {
                        "data": [
                            {"price": {"id": "price_1UF2bn1R997Fg4asAfyBu5PR"}, "quantity": 1}
                        ]
                    },
                }
            },
        }
        status, _ = self._post_event(event)
        self.assertEqual(status, 200)
        self.assertEqual(self._read_sales(), [])

    def test_paid_session_with_metadata_item_id_and_customer_details_email_is_fulfilled_once(self):
        event = {
            "id": "evt_paid_meta_1",
            "type": "checkout.session.completed",
            "data": {
                "object": {
                    "id": "cs_paid_meta_1",
                    "payment_status": "paid",
                    "payment_intent": "pi_123",
                    "customer_details": {"email": "buyer@example.com", "name": "Ada"},
                    "metadata": {"project": "termfx", "item_id": "ars"},
                }
            },
        }
        status1, _ = self._post_event(event)
        status2, _ = self._post_event(event)
        self.assertEqual(status1, 200)
        self.assertEqual(status2, 200)

        sales = self._read_sales()
        self.assertEqual(len(sales), 1)
        self.assertEqual(sales[0]["product_id"], "ars")
        self.assertEqual(sales[0]["email"], "buyer@example.com")
        self.assertEqual(sales[0]["event_id"], "evt_paid_meta_1")


class TestPackDistribution(unittest.TestCase):
    def test_build_dist_auto_generates_packed_sources_when_missing(self):
        import shutil
        import zipfile
        import pack_distribution

        packed_dir = REPO_ROOT / "products" / "packed"
        dist_dir = REPO_ROOT / "dist"
        shutil.rmtree(packed_dir, ignore_errors=True)
        shutil.rmtree(dist_dir, ignore_errors=True)

        pack_distribution.build_dist()

        zips = sorted(p.name for p in dist_dir.glob("*.zip"))
        self.assertEqual(
            zips,
            [
                "termfx-ars.zip",
                "termfx-david.zip",
                "termfx-deseret.zip",
                "termfx-light.zip",
                "termfx-maria.zip",
                "termfx-sacred-collection-bundle.zip",
                "termfx-sinai.zip",
                "termfx-sophia.zip",
                "termfx-stars.zip",
            ],
        )
        with zipfile.ZipFile(dist_dir / "termfx-sacred-collection-bundle.zip") as zf:
            names = set(zf.namelist())
            self.assertIn("ars.py", names)
            self.assertIn("ars-subtilior.wav", names)
            self.assertIn("README.txt", names)
            self.assertIn("LICENSE.md", names)


if __name__ == "__main__":
    unittest.main()
