# LIN UDS CSV Test Automation (CLI)

Automated, single-command LIN/UDS test runner driven entirely by `config\test_cases.csv`.

It directly reuses the already-compiled Microchip **APGDT001** Java bridge (`APGDT001Bridge.class`) and pure-Python protocol stack (`protocol/lin_protocol.py`, `protocol/uds_lin.py`) from the companion repository:

- Companion repo: https://github.com/mayurbundela2/LIN-UDS-Master-Analyzer
- Default local path: `C:\Users\2305-00006\OneDrive - BlueBinaries Engineering and Solutions Ltd\Documents\LINdevicesMicrochip\LIN_Library_API_Demo\Python_LIN_Analyzer`

## Prerequisites & Dependencies

| Dependency | Requirement | Notes |
|---|---|---|
| **Hardware** | Microchip **APGDT001** LIN Serial Analyzer | Uses built-in Windows USB HID driver (no extra driver install). |
| **OS** | Windows 10 / 11 (64-bit) | PowerShell or CMD. |
| **Python** | **3.10+** (tested on `3.13.5`) | **Standard library only** — no `pip install` needed. |
| **Java** | **JDK 17 or 18** (or JDK 8) | Required to run `APGDT001Bridge.class`. |
| **Companion repo** | `LIN-UDS-Master-Analyzer` (`Python_LIN_Analyzer` folder) | Must contain `bridge\APGDT001Bridge.class`, `lib\*.jar` (incl. `javafx-base-17.0.12-win.jar` and `jaxb-api-2.3.1.jar`), `protocol\lin_protocol.py`, and `protocol\uds_lin.py`. |

> **Important:** On another PC where `Python_LIN_Analyzer` is in a different folder, pass `--ref-dir "<path>"` (Python) or `-RefDir "<path>"` (PowerShell).
>
> **Why `lib/` and `results/` are excluded from Git:** Microchip vendor JARs are already managed in `LIN-UDS-Master-Analyzer`, and timestamped test reports are generated locally at runtime.
>
> **Legacy files:** `java/LinApiBridge.java` and `build_java.bat` are from the original starter template and are **not used** by `lin_uds_runner.py`.

## Quick Start (PowerShell / Terminal)

1. Edit your test cases in `config\test_cases.csv` (enable/disable rows with `true`/`false`).
2. Validate without hardware:
   ```powershell
   # Recommended (works even when PowerShell script execution is disabled)
   py -3 lin_uds_runner.py --cases config\test_cases.csv --dry-run

   # Or via PowerShell wrapper
   powershell -ExecutionPolicy Bypass -File .\run_tests.ps1 -DryRun
   ```
3. Run all enabled test cases against connected APGDT001 hardware in one run:
   ```powershell
   py -3 lin_uds_runner.py --cases config\test_cases.csv --baud 19200
   ```
   Or via PowerShell wrapper:
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\run_tests.ps1 -Cases config\test_cases.csv -Baud 19200
   ```

### Optional Arguments
| Python flag | PowerShell flag | Description |
|---|---|---|
| `--cases` | `-Cases` | Path to CSV file (default: `config\test_cases.csv`) |
| `--baud` | `-Baud` | LIN baud rate (default: `19200`) |
| `--ref-dir` | `-RefDir` | Path to `Python_LIN_Analyzer` folder |
| `--java` | `-Java` | Explicit path to `java.exe` |
| `--dry-run` | `-DryRun` | Validate CSV and print LIN frames without hardware |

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

## Troubleshooting
- **`run_tests.ps1 cannot be loaded because running scripts is disabled`**: Use `powershell -ExecutionPolicy Bypass -File .\run_tests.ps1 ...` or run `py -3 lin_uds_runner.py ...` directly.
- **`Python was not found` (Microsoft Store alias)**: Use `py -3` instead of `python`.
- **`Reference project directory not found`**: Pass `--ref-dir "<path-to-Python_LIN_Analyzer>"`.
- **`Compiled APGDT001Bridge.class not found`**: Run `setup.ps1` inside `LIN-UDS-Master-Analyzer\LIN_Library_API_Demo\Python_LIN_Analyzer`.
