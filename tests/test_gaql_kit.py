import json, os, sys, threading, unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import gaql_kit as g

EX = os.path.join(os.path.dirname(__file__), "..", "examples")


class T(unittest.TestCase):
    def test_build_and_lint_roundtrip(self):
        q = g.build_query("campaign", ["campaign.name", "metrics.clicks"], ["campaign.status = 'ENABLED'"],
                          "LAST_7_DAYS", "metrics.clicks", True, 5)
        self.assertIn("segments.date DURING LAST_7_DAYS", q)
        self.assertEqual([l for l in g.lint(q) if l[0] == "error"], [])

    def test_lint_errors(self):
        self.assertTrue(any(l == "error" for l, _ in g.lint("SELECT x FROM campaign")))
        self.assertTrue(any("DURING" in m for _, m in g.lint(
            "SELECT campaign.id FROM campaign WHERE segments.date DURING LAST_YEAR")))

    def test_report(self):
        rows = g.enrich(g.rows_from_response(json.load(open(f"{EX}/respuesta.json"))))
        self.assertEqual(rows[0]["cost"], 420.5)
        self.assertEqual(rows[0]["ctr_%"], 7.0)
        self.assertIsNone(rows[1]["cpa"])

    def test_run_against_mock(self):
        seen = {}

        class H(BaseHTTPRequestHandler):
            def do_POST(self):
                seen["path"] = self.path
                seen["dev"] = self.headers["developer-token"]
                seen["auth"] = self.headers["Authorization"]
                seen["body"] = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                out = json.dumps(json.load(open(f"{EX}/respuesta.json"))).encode()
                self.send_response(200); self.end_headers(); self.wfile.write(out)
            def log_message(self, *a): pass

        s = HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        env = {"GOOGLE_ADS_DEVELOPER_TOKEN": "dev", "GOOGLE_ADS_CUSTOMER_ID": "123-456-7890",
               "GOOGLE_ADS_ACCESS_TOKEN": "tok", "GOOGLE_ADS_API_BASE": f"http://127.0.0.1:{s.server_port}"}
        data = g.run_query("SELECT campaign.id FROM campaign", env)
        s.shutdown()
        self.assertEqual(seen["path"], "/v22/customers/1234567890/googleAds:searchStream")
        self.assertEqual((seen["dev"], seen["auth"]), ("dev", "Bearer tok"))
        self.assertEqual(len(g.rows_from_response(data)), 3)


if __name__ == "__main__":
    unittest.main()
