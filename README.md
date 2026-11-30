# CrashLens

### AI-Powered Vehicle Accident Damage Assessment & Repair-Cost Estimation System

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-backend-009688?logo=fastapi&logoColor=white)
![Flutter](https://img.shields.io/badge/Flutter-3.41-02569B?logo=flutter&logoColor=white)
![Firebase](https://img.shields.io/badge/Firebase-Auth%20%7C%20Firestore%20%7C%20Storage-FFCA28?logo=firebase&logoColor=black)
![Android](https://img.shields.io/badge/Android-API%2024%2B-3DDC84?logo=android&logoColor=white)

<img src='https://img.freepik.com/premium-photo/car-crash-accident-road_293060-1.jpg' alt='car crashed' width='1000'>

---

## 1. Project Overview

CrashLens is an AI-powered system that assesses vehicle accident damage from
photos and estimates repair cost automatically. It combines computer vision
(damage detection, part segmentation), OCR (Najm accident report reading),
severity classification, and a rule-based cost model to turn a set of damage
photos into a structured, QR-verifiable repair estimate report.

The system has three parts:

- **Flutter mobile app** — the user-facing Android app (RTL/Arabic): vehicle
  management, case submission, report viewing, admin review, objections.
- **FastAPI backend** — OCR, AI inference (damage detection, part
  segmentation, severity), cost estimation, and report generation/verification.
- **Firebase** — authentication (phone OTP), Firestore (cases, reports,
  objections), and storage.

## 2. Repository Structure

```
2026-GP1-Group7/
├── backend_api/            # FastAPI backend
│   ├── main.py              # App entrypoint (loads Firebase, mounts routers)
│   ├── routes/               # API routes (OCR, Najm, detection, verify, reports)
│   ├── services/              # Business logic: detection, severity, part
│   │                           segmentation, cost estimation, report signing
│   ├── models/                 # Pydantic models
│   ├── tests/                   # Pytest test suite
│   ├── vehicle_values_pipeline/  # Vehicle market-value lookup pipeline
│   ├── weight/                   # Model weights — NOT in git, see §4
│   ├── keys/                      # Ed25519 signing keys — NOT in git, see §4
│   └── requirements.txt
├── mobile_app/              # Flutter app
│   ├── lib/                  # Screens, services, widgets
│   └── assets/                # Images/icons used by the app
├── ml_model/                # Model training/experimentation (not run at
│   ├── training/              # serving time — the backend loads from
│   └── weights/                # backend_api/weight/ instead)
├── docs/                    # Reports, proposal, sprint documentation
├── AUTHORS                  # Team & supervisor
└── README.md
```

## 3. Requirements

- **Python** 3.10+ (developed/tested with 3.10.6)
- **Flutter** 3.41.2 (stable channel) / **Dart** 3.11.0 — or any Flutter
  version satisfying the `sdk: ^3.11.0` constraint in `mobile_app/pubspec.yaml`
- **Android** 7.0 (API 24) or later, for installing/running the app
- A computer and an Android phone **on the same Wi-Fi network** (the app
  talks to the backend over your LAN — see §4/§5)

## 4. Backend Setup and Run

All commands below are run from `backend_api/`.

### 4.1 Create a virtual environment and install dependencies

```bash
cd backend_api
python -m venv venv
venv\Scripts\activate          # Windows
# source venv/bin/activate     # macOS/Linux
pip install -r requirements.txt
```

### 4.2 Place the model weights

The model weight files are **not committed to the repository** (they're
large binaries, distributed separately — ask the team for a download link).
Place them at these exact paths, under `backend_api/weight/`:

| File | Purpose |
|---|---|
| `weight/best.pt` | YOLOv8 damage detection |
| `weight/severity_resnet50_ordinal_csp650_v1.pth` | Severity classification (ResNet50) |
| `weight/part_seg_exp04.pt` | Vehicle part segmentation |
| `weight/best-seg-detection.pt` | Damage segmentation masks (feeds severity fusion) |

The backend fails fast at startup/first use if any of these are missing —
that's intentional, so a missing weight is caught immediately.

### 4.3 Place the Firebase and signing keys

These are provided separately by the team, not in the repo:

- Firebase service-account key → `backend_api/serviceAccountKey.json`
- Ed25519 report-signing keys → `backend_api/keys/crashlens_private.pem` and
  `backend_api/keys/crashlens_public.pem`

### 4.4 Find your computer's local IP

- **Windows**: open a terminal and run `ipconfig`, look for "IPv4 Address"
  under your active Wi-Fi adapter (e.g. `192.168.1.23`).
- **macOS/Linux**: run `ifconfig` or `ip addr`, look for the `inet` address
  on your Wi-Fi interface.

Make sure your firewall allows inbound connections on the port you run the
server on (see below) — Windows may prompt to allow Python/uvicorn through
the firewall the first time you run it; accept it for private networks.

### 4.5 Start the server

Run it bound to all interfaces so the phone (on the same Wi-Fi) can reach it,
and set `CRASHLENS_BASE_URL` to your machine's IP so QR codes embedded in
reports point somewhere the phone can actually load:

```bash
set CRASHLENS_BASE_URL=http://<your-local-ip>:8000      # Windows (cmd)
$env:CRASHLENS_BASE_URL="http://<your-local-ip>:8000"    # Windows (PowerShell)
# export CRASHLENS_BASE_URL=http://<your-local-ip>:8000  # macOS/Linux

uvicorn main:app --host 0.0.0.0 --port 8000
```

The backend is now reachable at `http://<your-local-ip>:8000` from any
device on the same Wi-Fi network, including the phone running the app.

## 5. Installing and Running the APK

1. Transfer `G7_CrashLens_Executable.apk` (provided alongside this
   repository, not inside it) to the Android phone.
2. On the phone, allow installing from unknown sources (Settings → Apps →
   Special app access → Install unknown apps → enable it for the app you
   used to open the file, e.g. Files/Chrome), then open the APK to install.
3. **Backend address**: the app does not have an in-app setting for the
   backend URL — it's a compile-time constant, baked into the APK at build
   time, the APK must be rebuilt before use — edit the
   constant in each of the following files to `http://<your-local-ip>:8000`,
   then rebuild (§6):
   - `mobile_app/lib/services/ocr_service.dart` (line 7)
   - `mobile_app/lib/services/report_service.dart` (line 34)
   - `mobile_app/lib/screens/submit_case/submit_case_screen.dart` (line 93)
   - `mobile_app/lib/screens/admin/edits/add_damage_screen.dart` (line 39)
   - `mobile_app/lib/screens/admin/edits/edit_damages_screen.dart` (line 36)
   - `mobile_app/lib/screens/admin/edits/edit_single_damage_screen.dart` (line 45)
   - `mobile_app/lib/screens/admin/reviews/admin_claim_details_screen.dart` (line 24)

## 6. Running from Source (Optional)

```bash
cd mobile_app
flutter pub get
flutter run
```

> Requires a connected physical device or emulator. If running on a physical
> phone against a backend on your computer, update the same IP constants
> listed in §5 first.



To build a release APK yourself instead of running on a connected device:

```bash
flutter build apk --release
```

## 7. Testing Information

**QR verification page**: each finalized report embeds a QR code pointing to
`http://<backend-host>:8000/verify/{report_id}` (served by the backend you
started in §4 — the same `CRASHLENS_BASE_URL` you configured). Scanning it,
or opening that URL directly, shows the public verification page for that
report.

**Suggested test steps**:

1. Sign in as the test user and add a vehicle using the OCR flow (scan/upload
   a Najm report).
2. Submit a new accident case with damage photos for that vehicle.
3. Sign in as the test admin, review the case, and approve it.
4. As the user, view the generated report and verify it via the QR
   code/verification page.
5. Submit an objection on the case and confirm it reaches the admin view.

## 8. Repository

<https://github.com/leen449/2026-GP1-Group7>

## 9. Team Members

- Sarah Alruwayte (Leader)
- Aryam Almutairi
- Atheer Budie
- Leen Binmueqal

Supervisor: Dr. Luluah Alhusain
King Saud University, 2026
