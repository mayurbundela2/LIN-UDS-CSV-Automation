#!/usr/bin/env python3
"""
CSV-driven LIN UDS automated test runner.

Directly reuses the reference Microchip APGDT001 bridge and protocol modules from:
  LINdevicesMicrochip/LIN_Library_API_Demo/Python_LIN_Analyzer

CSV columns:
  test_id,description,service,did,data,nad,expected_prefix,expected_nrc,
  timeout_ms,poll_interval_ms,max_retries,enabled

Supported services:
  - 22  : ReadDataByIdentifier (single-frame or multi-frame LIN-TP RX)
  - 2E  : WriteDataByIdentifier (single-frame or multi-frame LIN-TP TX)
  - 10  : DiagnosticSessionControl (session byte in `data`, e.g. 01/02/03)
  - RAW : Arbitrary UDS bytes in `data` (e.g. 3E 00, 19 02 FF)
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
DEFAULT_CASES = ROOT / "config" / "test_cases.csv"
RESULTS_DIR = ROOT / "results"

DEFAULT_REF_DIR = Path(
    r"C:\Users\2305-00006\OneDrive - BlueBinaries Engineering and Solutions Ltd"
    r"\Documents\LINdevicesMicrochip\LIN_Library_API_Demo\Python_LIN_Analyzer"
)

BRIDGE_CLASS = "APGDT001Bridge"
LIN_DIAG_REQUEST_ID = 0x3C
LIN_DIAG_RESPONSE_ID = 0x3D


def _import_reference_protocol(ref_dir: Path):
    """Import lin_protocol and uds_lin from the reference Python_LIN_Analyzer folder."""
    ref_str = str(ref_dir)
    if not ref_dir.is_dir():
        raise FileNotFoundError(f"Reference project directory not found: {ref_dir}")
    if ref_str not in sys.path:
        sys.path.insert(0, ref_str)
    from protocol import lin_protocol, uds_lin  # type: ignore

    return lin_protocol, uds_lin


def _find_java_exe(explicit: str | None) -> str:
    if explicit:
        return explicit
    for base in (Path(r"C:\Program Files\Java"), Path(r"C:\Program Files (x86)\Java")):
        if base.is_dir():
            for child in sorted(base.iterdir(), reverse=True):
                name = child.name.lower()
                if "jre1.8" in name or "jdk1.8" in name:
                    candidate = child / "bin" / "java.exe"
                    if candidate.is_file():
                        return str(candidate)
    found = shutil.which("java")
    if found:
        return found
    raise FileNotFoundError("Java runtime not found. Install JDK 17/18 or JDK 8, or pass --java.")


def _parse_hex_bytes(value: str) -> list[int]:
    clean = (value or "").replace(",", " ").replace("-", " ").strip()
    if not clean:
        return []
    out: list[int] = []
    for tok in clean.split():
        t = tok.lower()
        if t.startswith("0x"):
            t = t[2:]
        if not t or len(t) > 2:
            raise ValueError(f"Invalid hex byte '{tok}'")
        b = int(t, 16)
        if not 0x00 <= b <= 0xFF:
            raise ValueError(f"Byte '{tok}' out of 0x00..0xFF")
        out.append(b)
    return out


def _fmt_hex(data: list[int] | bytes) -> str:
    return " ".join(f"{b & 0xFF:02X}" for b in data)


def load_cases(path: Path | str) -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        for row_num, row in enumerate(reader, start=2):
            enabled_raw = (row.get("enabled", "true") or "true").strip().lower()
            if enabled_raw in ("0", "false", "no", "n", "off"):
                continue
            if enabled_raw not in ("1", "true", "yes", "y", "on"):
                raise ValueError(f"Row {row_num}: invalid enabled value '{row.get('enabled')}'")

            test_id = (row.get("test_id") or f"TC_{len(cases) + 1:03d}").strip()
            description = (row.get("description") or "").strip()
            service_raw = (row.get("service") or "22").strip().upper().replace("0X", "")
            did_raw = (row.get("did") or "").strip().upper().replace("0X", "")
            data_bytes = _parse_hex_bytes(row.get("data") or "")
            nad = int((row.get("nad") or "0x01").strip(), 0)
            if not 0x00 <= nad <= 0xFF:
                raise ValueError(f"{test_id}: NAD must be 0..255")

            expected_prefix = _parse_hex_bytes(row.get("expected_prefix") or "")
            expected_nrc_bytes = _parse_hex_bytes(row.get("expected_nrc") or "")
            if len(expected_nrc_bytes) > 1:
                raise ValueError(f"{test_id}: expected_nrc must be a single hex byte (e.g. 31)")
            expected_nrc = expected_nrc_bytes[0] if expected_nrc_bytes else None

            timeout_ms = int((row.get("timeout_ms") or "1500").strip())
            poll_interval_ms = int((row.get("poll_interval_ms") or "25").strip())
            max_retries = int((row.get("max_retries") or "5").strip())
            if timeout_ms <= 0:
                raise ValueError(f"{test_id}: timeout_ms must be > 0")
            if poll_interval_ms < 0:
                raise ValueError(f"{test_id}: poll_interval_ms must be >= 0")
            if max_retries <= 0:
                raise ValueError(f"{test_id}: max_retries must be > 0")

            did: int | None = None
            session: int | None = None
            sid: int

            if service_raw == "22":
                if len(did_raw) != 4:
                    raise ValueError(f"{test_id}: service 22 requires 4-hex DID")
                did = int(did_raw, 16)
                sid = 0x22
            elif service_raw == "2E":
                if len(did_raw) != 4:
                    raise ValueError(f"{test_id}: service 2E requires 4-hex DID")
                if not data_bytes:
                    raise ValueError(f"{test_id}: service 2E requires hex bytes in 'data'")
                did = int(did_raw, 16)
                sid = 0x2E
            elif service_raw == "10":
                if len(data_bytes) != 1:
                    raise ValueError(f"{test_id}: service 10 requires 1 session byte in 'data' (e.g. 03)")
                session = data_bytes[0]
                sid = 0x10
            elif service_raw == "RAW":
                if not data_bytes:
                    raise ValueError(f"{test_id}: service RAW requires UDS hex bytes in 'data'")
                sid = -1
            else:
                raise ValueError(
                    f"{test_id}: unsupported service '{service_raw}' (use 22, 2E, 10, or RAW)"
                )

            cases.append({
                "test_id": test_id,
                "description": description,
                "service": service_raw,
                "sid": sid,
                "did": did,
                "did_hex": f"{did:04X}" if did is not None else "",
                "data": data_bytes,
                "session": session,
                "nad": nad,
                "expected_prefix": expected_prefix,
                "expected_nrc": expected_nrc,
                "timeout_ms": timeout_ms,
                "poll_interval_ms": poll_interval_ms,
                "max_retries": max_retries,
            })
    return cases


def build_request(case: dict[str, Any], uds_lin: Any):
    return uds_lin.encode_uds_request(
        nad=case["nad"],
        sid=case["sid"],
        did=case["did"],
        write_data=case["data"] if case["sid"] == 0x2E else (),
        session=case["session"],
        raw_uds_bytes=case["data"] if case["sid"] == -1 else (),
    )


def evaluate_decoded(case: dict[str, Any], req: Any, decoded: Any) -> tuple[bool, str]:
    actual_hex = _fmt_hex(decoded.uds_bytes)
    if case["expected_nrc"] is not None:
        exp_nrc = case["expected_nrc"]
        expected = [0x7F, req.sid, exp_nrc]
        ok = decoded.uds_bytes[:3] == expected
        return (
            ok,
            f"UDS={actual_hex}; expected NRC 7F {req.sid:02X} {exp_nrc:02X} | {decoded.details}",
        )

    if case["expected_prefix"]:
        prefix = case["expected_prefix"]
    elif req.sid == 0x22 and req.did is not None:
        prefix = [0x62, (req.did >> 8) & 0xFF, req.did & 0xFF]
    elif req.sid == 0x2E and req.did is not None:
        prefix = [0x6E, (req.did >> 8) & 0xFF, req.did & 0xFF]
    elif req.sid == 0x10 and case["session"] is not None:
        prefix = [0x50, case["session"]]
    else:
        prefix = [(req.sid + 0x40) & 0xFF]

    ok = decoded.uds_bytes[: len(prefix)] == prefix
    return (
        ok,
        f"UDS={actual_hex}; expected prefix {_fmt_hex(prefix)} | {decoded.details}",
    )


class APGDT001BridgeRunner:
    """Blocking CLI client for the reference JSON-line APGDT001Bridge subprocess."""

    def __init__(self, ref_dir: Path, baud: int, java_exe: str | None = None) -> None:
        bridge_dir = ref_dir / "bridge"
        lib_dir = ref_dir / "lib"
        if not (bridge_dir / f"{BRIDGE_CLASS}.class").is_file():
            raise FileNotFoundError(
                f"Compiled {BRIDGE_CLASS}.class not found in {bridge_dir}"
            )
        if not lib_dir.is_dir() or not any(lib_dir.glob("*.jar")):
            raise FileNotFoundError(f"Microchip JAR library directory not found: {lib_dir}")

        java = _find_java_exe(java_exe)
        cp = os.pathsep.join([str(bridge_dir), str(lib_dir / "*")])
        creation_flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        self.events: queue.Queue[dict[str, Any]] = queue.Queue()
        self.proc = subprocess.Popen(
            [java, "-cp", cp, BRIDGE_CLASS, str(baud)],
            cwd=str(ref_dir),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            creationflags=creation_flags,
        )
        self._write_lock = threading.Lock()
        self._reader = threading.Thread(target=self._read_loop, daemon=True)
        self._reader.start()

        deadline = time.monotonic() + 30.0
        while time.monotonic() < deadline:
            try:
                msg = self.events.get(timeout=0.25)
            except queue.Empty:
                if self.proc.poll() is not None:
                    raise RuntimeError("APGDT001Bridge exited during initialization")
                continue
            mtype = msg.get("type")
            if mtype == "connected":
                return
            if mtype == "error":
                raise RuntimeError(msg.get("message", "Bridge initialization error"))
            if mtype in ("status", "log"):
                print(f"  [BRIDGE] {msg.get('message', '')}")
        raise TimeoutError("Timed out waiting for APGDT001Bridge 'connected' event")

    def _read_loop(self) -> None:
        assert self.proc.stdout is not None
        for raw_line in self.proc.stdout:
            line = raw_line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
                if not isinstance(obj, dict):
                    obj = {"type": "log", "message": line}
            except json.JSONDecodeError:
                obj = {"type": "log", "message": line}
            self.events.put(obj)

    def drain_events(self) -> None:
        while True:
            try:
                self.events.get_nowait()
            except queue.Empty:
                return

    def _send(self, cmd: str) -> None:
        if self.proc.poll() is not None or self.proc.stdin is None:
            raise RuntimeError("APGDT001Bridge process is not running")
        with self._write_lock:
            self.proc.stdin.write(cmd + "\n")
            self.proc.stdin.flush()

    def send_tx_frame(self, pid: int, data_with_checksum: list[int]) -> None:
        bytes_hex = " ".join(f"{b & 0xFF:02X}" for b in data_with_checksum)
        self._send(f"TX {pid & 0xFF:02X} {bytes_hex}")

    def send_header(self, pid: int) -> None:
        self._send(f"HEADER {pid & 0xFF:02X}")

    def poll_event(self, timeout_s: float) -> dict[str, Any] | None:
        try:
            return self.events.get(timeout=max(0.01, timeout_s))
        except queue.Empty:
            return None

    def close(self) -> None:
        if self.proc.poll() is None:
            try:
                self._send("QUIT")
                self.proc.wait(timeout=3.0)
            except Exception:
                self.proc.terminate()
                try:
                    self.proc.wait(timeout=1.5)
                except Exception:
                    self.proc.kill()


def execute_case(
    case: dict[str, Any],
    bridge: APGDT001BridgeRunner,
    lin_protocol: Any,
    uds_lin: Any,
) -> dict[str, Any]:
    req = build_request(case, uds_lin)
    pid_3c = lin_protocol.calculate_pid(LIN_DIAG_REQUEST_ID)
    pid_3d = lin_protocol.calculate_pid(LIN_DIAG_RESPONSE_ID)

    tp = uds_lin.LinTpStateMachine(max_no_response_retries=case["max_retries"])
    first_payload = tp.start_request(req)
    bridge.drain_events()

    def tx_payload(payload: list[int]) -> None:
        chk = lin_protocol.calculate_checksum(payload, pid_3c, enhanced=False)
        bridge.send_tx_frame(pid_3c, [*payload, chk])

    tx_payload(first_payload)
    deadline = time.monotonic() + (case["timeout_ms"] / 1000.0)
    next_3d_at: float | None = None
    last_3d_sent = False
    raw_frames: list[str] = []

    while time.monotonic() < deadline:
        now = time.monotonic()
        if next_3d_at is not None and now >= next_3d_at and not tp.waiting_for_3d:
            tp.waiting_for_3d = True
            bridge.send_header(pid_3d)
            last_3d_sent = True
            next_3d_at = None

        wait_s = 0.05
        if next_3d_at is not None:
            wait_s = min(wait_s, max(0.005, next_3d_at - time.monotonic()))
        wait_s = min(wait_s, max(0.005, deadline - time.monotonic()))

        msg = bridge.poll_event(wait_s)
        if msg is None:
            continue
        mtype = msg.get("type")
        if mtype == "error":
            return {
                "test_id": case["test_id"],
                "service": case["service"],
                "did": case["did_hex"],
                "status": "ERROR",
                "details": msg.get("message", "Bridge error"),
                "raw_frame": " | ".join(raw_frames),
            }
        if mtype != "frame":
            continue

        frame_id = int(str(msg.get("id", "0")), 16)
        err = int(msg.get("error", 0))
        data_str = str(msg.get("data", ""))

        if frame_id == LIN_DIAG_REQUEST_ID:
            step = tp.on_tx_frame_captured(data_str, err, auto_poll_enabled=True)
            if step.next_tx_payload is not None:
                tx_payload(step.next_tx_payload)
            elif step.schedule_3d_delay_ms is not None:
                next_3d_at = time.monotonic() + (step.schedule_3d_delay_ms / 1000.0)
            continue

        if frame_id == LIN_DIAG_RESPONSE_ID:
            if data_str:
                raw_frames.append(data_str)
            step = tp.on_rx_frame(data_str, err, auto_poll_enabled=True)
            if step.decoded_response is not None and not step.decoded_response.is_response_pending:
                ok, details = evaluate_decoded(case, req, step.decoded_response)
                return {
                    "test_id": case["test_id"],
                    "service": case["service"],
                    "did": case["did_hex"],
                    "status": "PASS" if ok else "FAIL",
                    "details": details,
                    "raw_frame": " | ".join(raw_frames),
                }
            if step.polling_stopped:
                return {
                    "test_id": case["test_id"],
                    "service": case["service"],
                    "did": case["did_hex"],
                    "status": "FAIL",
                    "details": step.status_banner or "No valid response received",
                    "raw_frame": " | ".join(raw_frames),
                }
            if step.schedule_3d_delay_ms is not None:
                delay_ms = (
                    case["poll_interval_ms"]
                    if step.schedule_3d_delay_ms < 0
                    else step.schedule_3d_delay_ms
                )
                next_3d_at = time.monotonic() + (delay_ms / 1000.0)

    detail = (
        f"Timeout after {case['timeout_ms']} ms waiting for LIN 0x3D response"
        if last_3d_sent
        else f"Timeout after {case['timeout_ms']} ms waiting for 0x3C echo"
    )
    return {
        "test_id": case["test_id"],
        "service": case["service"],
        "did": case["did_hex"],
        "status": "FAIL",
        "details": detail,
        "raw_frame": " | ".join(raw_frames),
    }


def run_tests(
    cases: list[dict[str, Any]],
    lin_protocol: Any,
    uds_lin: Any,
    bridge: APGDT001BridgeRunner | None = None,
    dry_run: bool = False,
) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for case in cases:
        req = build_request(case, uds_lin)
        label = case["description"] or req.description
        print(f"\n[{case['test_id']}] {label}")
        print(f"  Request ({req.transport_summary}): {req.description}")
        for idx, frame in enumerate(req.frames):
            print(f"    0x3C[{idx}]: {_fmt_hex(frame)}")

        if dry_run:
            result = {
                "test_id": case["test_id"],
                "service": case["service"],
                "did": case["did_hex"],
                "status": "DRY-RUN",
                "details": f"Validated {req.transport_summary}: {req.description}",
                "raw_frame": "",
            }
            print(f"  DRY-RUN: {result['details']}")
        else:
            assert bridge is not None
            try:
                result = execute_case(case, bridge, lin_protocol, uds_lin)
            except Exception as exc:
                result = {
                    "test_id": case["test_id"],
                    "service": case["service"],
                    "did": case["did_hex"],
                    "status": "ERROR",
                    "details": str(exc),
                    "raw_frame": "",
                }
            print(f"  {result['status']}: {result['details']}")

        results.append(result)
    return results


def save_reports(results: list[dict[str, Any]]) -> tuple[Path, Path]:
    RESULTS_DIR.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    json_path = RESULTS_DIR / f"uds_report_{stamp}.json"
    csv_path = RESULTS_DIR / f"uds_report_{stamp}.csv"
    json_path.write_text(json.dumps(results, indent=2), encoding="utf-8")
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        fields = ["test_id", "service", "did", "status", "details", "raw_frame"]
        writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(results)
    return json_path, csv_path


def print_summary_table(results: list[dict[str, Any]]) -> None:
    print("\n================ RESULTS TABLE ================")
    print(f"{'TEST ID':<10} {'SVC':<5} {'DID':<6} {'STATUS':<8} DETAILS")
    print("-" * 80)
    for r in results:
        detail = r["details"].replace("\n", " ")
        if len(detail) > 65:
            detail = detail[:62] + "..."
        print(
            f"{r['test_id']:<10} {r.get('service', ''):<5} {r.get('did', ''):<6} "
            f"{r['status']:<8} {detail}"
        )
    print("-" * 80)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Automated CSV-driven LIN UDS test runner (Microchip APGDT001)"
    )
    parser.add_argument("--cases", default=str(DEFAULT_CASES), help="Test case CSV file")
    parser.add_argument("--baud", type=int, default=19200, help="LIN baud rate")
    parser.add_argument(
        "--ref-dir",
        default=str(DEFAULT_REF_DIR),
        help="Path to LINdevicesMicrochip/LIN_Library_API_Demo/Python_LIN_Analyzer",
    )
    parser.add_argument("--java", default=None, help="Explicit java.exe path")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate CSV test cases and display LIN frames without accessing hardware",
    )
    args = parser.parse_args()

    try:
        ref_dir = Path(args.ref_dir)
        lin_protocol, uds_lin = _import_reference_protocol(ref_dir)
        cases = load_cases(args.cases)
        if not cases:
            print("No enabled test cases found in CSV.")
            return 2

        print(f"Loaded {len(cases)} enabled test case(s) from {args.cases}")
        print(f"Using reference bridge/protocol: {ref_dir}")

        bridge: APGDT001BridgeRunner | None = None
        try:
            if not args.dry_run:
                bridge = APGDT001BridgeRunner(ref_dir, args.baud, args.java)
                print(f"APGDT001 connected at {args.baud} baud.")
            results = run_tests(cases, lin_protocol, uds_lin, bridge, args.dry_run)
        finally:
            if bridge is not None:
                bridge.close()

        json_path, csv_path = save_reports(results)
        print_summary_table(results)

        passed = sum(r["status"] == "PASS" for r in results)
        failed = sum(r["status"] == "FAIL" for r in results)
        errors = sum(r["status"] == "ERROR" for r in results)
        dry = sum(r["status"] == "DRY-RUN" for r in results)
        print(
            f"Total: {len(results)} | PASS: {passed} | FAIL: {failed} | "
            f"ERROR: {errors} | DRY-RUN: {dry}"
        )
        print(f"JSON report: {json_path}")
        print(f"CSV report : {csv_path}")
        return 0 if (args.dry_run or (failed == 0 and errors == 0)) else 1
    except Exception as exc:
        print(f"FATAL: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
