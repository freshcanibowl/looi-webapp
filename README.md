# $Looi Care & Rewards — Webapp + Android (Build 04.0)

Deployable package of the PAIR / AI Missy **$Looi Build 04.0** engine:
dual-unit ledger, merchant trust, secure checkout, alliance engine, financial
risk, and care & rewards — **synthetic only**. No real funds move, no patient
data is used, care access never requires purchase or points.

Derived 1:1 from `Looi_2_Build040` (147-item gate = 129 pytest functions +
18 legacy engine tests, all passing in this package).

## Run the webapp

```bash
python -m venv .venv
.venv\Scripts\activate          # Linux/macOS: source .venv/bin/activate
pip install -r api/requirements.txt
python api/server.py            # http://127.0.0.1:8000
```

First boot seeds the demo scenario (same one `demo040.py` validates) and
writes `api/demo-credentials.json` with logins:

| Login | Role |
|---|---|
| `member-a` | care member (reserve transport, view benefits) |
| `so` / `sc` / `sa` | sponsor owner / checker / auditor |
| `pc` | PAIR eligibility checker |
| `vc` | provider checker (fulfilment) |

Open http://127.0.0.1:8000 — installable PWA (manifest + service worker).

## Configuration

| Env var | Default | Meaning |
|---|---|---|
| `LOOI_DB` | `api/looi040.sqlite3` | SQLite database path |
| `LOOI_SEED_DEMO` | `1` | Seed demo scenario on first boot |
| `LOOI_SERVE_ALL` | `0` | Serve non-localhost (only behind a trusted reverse proxy) |
| `LOOI_ORIGIN` | `http://localhost:8080` | Allowed Origin for proxy deployments |

The server is **localhost-only by default**. Never expose it publicly without
TLS, auth hardening, and financial/legal review — the engine itself enforces
synthetic-only boundaries.

## Android

Two options:

### Option A — Capacitor (native shell, included config)

```bash
npm install @capacitor/core @capacitor/cli @capacitor/android
npx cap add android
npx cap sync
npx cap open android    # build/run from Android Studio
```

Or build directly (JDK from Android Studio, SDK at `%LOCALAPPDATA%\Android\Sdk`):

```bash
cd android
./gradlew assembleDebug   # → app/build/outputs/apk/debug/app-debug.apk
```

A prebuilt debug APK (`looi-care-debug.apk`) is included at the repo root —
sideload onto a device/emulator (Settings → allow unknown sources → install).

`capacitor.config.json` points the WebView at your dev server
(`http://10.0.2.2:8000` = host machine's port 8000 from the emulator).
For production, host the API on a TLS endpoint and set `server.url` to it.

### Option B — installable PWA (no build step)

Serve the API from a phone-reachable host (e.g. `LOOI_SERVE_ALL=1` on your LAN
with `--host`), open it in Chrome on Android, then **⋮ → Add to Home screen**.
The service worker makes the shell installable and offline-capable; API calls
always go network-first and are never cached.

## Test gates

```bash
# engine regression (147-item gate)
python -m pytest -q api/test_care40.py api/test_risk31.py api/test_alliance.py \
  api/test_checkout23.py api/test_trust.py api/test_dual.py api/test_core.py
python -m pytest -q api/legacy/test_engine.py
```

Verified 2026-11-28: **129 + 18 passed, 0 failed**; demo gate `PASS`,
`funds_moved=False`, `synthetic=True`.

## Safety boundary

All data is synthetic demo data. AI results are pre-scripted. The engine
**reminds, records, and drafts** — it never diagnoses or orders medication
changes. Not for clinical or financial production use.
