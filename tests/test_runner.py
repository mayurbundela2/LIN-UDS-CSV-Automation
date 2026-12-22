import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import lin_uds_runner as runner


class FakeBridge:
    """In-memory stand-in for APGDT001BridgeRunner to test full 0x3C/0x3D TP flow."""

    def __init__(self, responses_by_nad_or_seq):
        self.responses = list(responses_by_nad_or_seq)
        self.events = []
        self.sent_tx = []
        self.sent_headers = []
        self.lin_protocol, _ = runner._import_reference_protocol(runner.DEFAULT_REF_DIR)

    def drain_events(self):
        self.events.clear()

    def send_tx_frame(self, pid, data_with_checksum):
        self.sent_tx.append((pid, data_with_checksum))
        # Echo 0x3C back as hardware does
        self.events.append({
            "type": "frame",
            "id": "3C",
            "pid": f"{pid:02X}",
            "data": " ".join(f"{b:02X}" for b in data_with_checksum),
            "error": 0,
        })

    def send_header(self, pid):
        self.sent_headers.append(pid)
        if not self.responses:
            self.events.append({"type": "frame", "id": "3D", "pid": f"{pid:02X}", "data": "", "error": 1})
            return
        payload8 = self.responses.pop(0)
        chk = self.lin_protocol.calculate_checksum(payload8, pid, enhanced=False)
        frame9 = [*payload8, chk]
        self.events.append({
            "type": "frame",
            "id": "3D",
            "pid": f"{pid:02X}",
            "data": " ".join(f"{b:02X}" for b in frame9),
            "error": 0,
        })

    def poll_event(self, timeout_s):
        if self.events:
            return self.events.pop(0)
        return None


class TestLinUdsRunner(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lin_protocol, cls.uds_lin = runner._import_reference_protocol(runner.DEFAULT_REF_DIR)

    def test_load_default_csv(self):
        cases = runner.load_cases(runner.DEFAULT_CASES)
        self.assertGreaterEqual(len(cases), 4)
        self.assertEqual(cases[0]["service"], "22")
        self.assertEqual(cases[0]["did_hex"], "F18A")

    def test_invalid_nrc_rejected(self):
        with tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False, encoding="utf-8") as f:
            f.write(
                "test_id,description,service,did,data,nad,expected_prefix,expected_nrc,timeout_ms,poll_interval_ms,max_retries,enabled\n"
                "T1,bad nrc,22,F18A,,0x01,,31 32,1000,25,3,true\n"
            )
            tmp_path = Path(f.name)
        try:
            with self.assertRaises(ValueError):
                runner.load_cases(tmp_path)
        finally:
            tmp_path.unlink(missing_ok=True)

    def test_single_frame_positive_and_nrc78(self):
        case = {
            "test_id": "TC_001", "description": "Read F18A", "service": "22",
            "sid": 0x22, "did": 0xF18A, "did_hex": "F18A", "data": [],
            "session": None, "nad": 0x01, "expected_prefix": [0x62, 0xF1, 0x8A],
            "expected_nrc": None, "timeout_ms": 1500, "poll_interval_ms": 5, "max_retries": 3,
        }
        bridge = FakeBridge([
            # First response: NRC 0x78 Response Pending
            [0x01, 0x03, 0x7F, 0x22, 0x78, 0xFF, 0xFF, 0xFF],
            # Second response: Positive 62 F1 8A 41 42
            [0x01, 0x05, 0x62, 0xF1, 0x8A, 0x41, 0x42, 0xFF],
        ])
        res = runner.execute_case(case, bridge, self.lin_protocol, self.uds_lin)
        self.assertEqual(res["status"], "PASS")
        self.assertEqual(len(bridge.sent_headers), 2)

    def test_negative_response_expected(self):
        case = {
            "test_id": "TC_004", "description": "NRC 31", "service": "22",
            "sid": 0x22, "did": 0xF1FF, "did_hex": "F1FF", "data": [],
            "session": None, "nad": 0x01, "expected_prefix": [],
            "expected_nrc": 0x31, "timeout_ms": 1500, "poll_interval_ms": 5, "max_retries": 3,
        }
        bridge = FakeBridge([[0x01, 0x03, 0x7F, 0x22, 0x31, 0xFF, 0xFF, 0xFF]])
        res = runner.execute_case(case, bridge, self.lin_protocol, self.uds_lin)
        self.assertEqual(res["status"], "PASS")

    def test_multi_frame_write_tx_and_rx_response(self):
        case = {
            "test_id": "TC_007", "description": "Write 8 bytes", "service": "2E",
            "sid": 0x2E, "did": 0xF1A3, "did_hex": "F1A3",
            "data": [0x11, 0x22, 0x33, 0x44, 0x55, 0x66, 0x77, 0x88],
            "session": None, "nad": 0x01, "expected_prefix": [0x6E, 0xF1, 0xA3],
            "expected_nrc": None, "timeout_ms": 1500, "poll_interval_ms": 5, "max_retries": 3,
        }
        bridge = FakeBridge([[0x01, 0x03, 0x6E, 0xF1, 0xA3, 0xFF, 0xFF, 0xFF]])
        res = runner.execute_case(case, bridge, self.lin_protocol, self.uds_lin)
        self.assertEqual(res["status"], "PASS")
        # Must transmit FF + CF1 on 0x3C
        self.assertEqual(len(bridge.sent_tx), 2)
        self.assertEqual(len(bridge.sent_headers), 1)


if __name__ == "__main__":
    unittest.main()
