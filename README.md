# LIN UDS CSV Test Automation (CLI)

Automated, single-command LIN/UDS test runner driven entirely by `config\test_cases.csv`.

It directly reuses the already-compiled Microchip **APGDT001** Java bridge (`APGDT001Bridge.class`) and pure-Python protocol stack (`protocol/lin_protocol.py`, `protocol/uds_lin.py`) from:

`C:\Users\2305-00006\OneDrive - BlueBinaries Engineering and Solutions Ltd\Documents\LINdevicesMicrochip\LIN_Library_API_Demo\Python_LIN_Analyzer`

No separate `javac` build step or pip packages are required.

## Quick Start (PowerShell)

1. Edit your test cases in `config\test_cases.csv` (enable/disable rows with `true`/`false`).
2. Validate without hardware:
   ```powershell
   .\run_tests.ps1 -DryRun
   ```
3. Run all enabled test cases against connected APGDT001 hardware in one run:
   ```powershell
   .\run_tests.ps1
   ```
   Optional flags:
   ```powershell
   .\run_tests.ps1 -Cases config\my_tests.csv -Baud 19200
   .\run_tests.ps1 -RefDir "C:\path\to\Python_LIN_Analyzer"
   ```

Or run directly with Python:
```powershell
py -3 lin_uds_runner.py --dry-run
py -3 lin_uds_runner.py --cases config\test_cases.csv --baud 19200
```

## CSV Schema (`config\test_cases.csv`)

| Column | Description |
|---|---|
| `test_id` | Unique test identifier (e.g. `TC_001`) |
| `description` | Human-readable test description |
| `service` | `22` (Read DID), `2E` (Write DID), `10` (Session Control), or `RAW` (custom UDS) |
| `did` | 4-hex DID for `22` / `2E` (leave blank for `10` / `RAW`) |
| `data` | Hex bytes for `2E` write payload, `10` session byte (e.g. `03`), or `RAW` UDS bytes (e.g. `3E 00`) |
| `nad` | LIN node address (`0x01`, `1`, etc.) |
| `expected_prefix` | Expected positive UDS response hex prefix (defaults to `62 <DID>`, `6E <DID>`, or `50 <SESSION>`) |
| `expected_nrc` | Optional 1-byte NRC hex (e.g. `31` → expects `7F <SID> 31`) |
| `timeout_ms` | Total transaction timeout in ms |
| `poll_interval_ms` | Delay between `0x3D` header polls in ms |
| `max_retries` | Max consecutive no-response `0x3D` retries |
| `enabled` | `true` / `false` (`1`/`0`/`yes`/`no`) |

## What It Handles Automatically
- `0x3C` master request TX (Single Frame and multi-frame First + Consecutive Frames)
- `0x3D` master header auto-polling with configurable interval and retry limit
- Classic checksum verification on `0x3D` and NAD filtering
- Multi-frame `0x3D` response reassembly (FF + CF)
- NRC `0x78` (`ResponsePending`) keep-polling
- Console summary table + timestamped JSON and CSV reports in `results\`

## Unit Tests
```powershell
py -3 -m unittest discover -s tests -v
```
