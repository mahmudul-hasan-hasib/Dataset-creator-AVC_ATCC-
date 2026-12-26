# Frame Extractor — AVC / ATCC

Traffic video frame extraction, vehicle detection & tracking, collaborative review, and dataset export — powered by YOLO / RT-DETR and OC-SORT.

![Workspace demo — real-time AVC/ATCC vehicle detection, persistent OC-SORT `#ID` labels, and live extraction stats](Screenshots/workspace.gif)

*Live Workspace: detection boxes with persistent `#ID` labels and real-time extraction statistics.*

---

## Key Features

- **Two project modes** — switch between **AVC** and **ATCC** with per-project model weights, target classes, folders, and datasets.
- **Live video playback & frame stepping** — play/pause, seek, step frame-by-frame, and inspect detections directly in the browser with browser-playable preview copies.
- **AI detection & OC-SORT tracking** — class-agnostic NMS, two-stage Hungarian association with direction consistency and out-of-sequence recovery, persistent `#ID` labels on every detection, and confirmed-track-only display (`min_hits = 3`).
- **Partial & occluded box filtering** — minimum relative box size, frame-edge margin for small border-touching boxes, and IoA-based containment suppression to drop duplicated/near-duplicate overlapping detections.
- **Duplicate & cooldown frame skipping** — configurable frame step, blur filter, minimum vehicle count, cooldown gap, perceptual-hash deduplication, active-learning low-confidence path, rare-class boost, and per-class caps.
- **Batch queue** — queue multiple videos, run one extraction job at a time, pause/resume/stop jobs, and inspect logs and status.
- **Multi-user review & work distribution** — admin-managed accounts, reviewer roles, shared review tasks, even distribution of pending frames in consecutive blocks, and frame accept/reject/edit workflows.
- **Dataset & export** — Roboflow-style `train/valid/test` splits with normalized YOLO labels, `data.yaml`, `annotations.json`, optional COCO annotations, and versioned `.zip` exports of accepted frames.
- **Custom model loading** — load your own YOLO / RT-DETR weights (e.g. `surveyv5.pt`, `avc.pt`) per project and pick target vehicle classes in Settings.
- **Video & job removal** — remove a video from the input folder or delete a stopped/completed job from the batch queue (optionally deleting its output folder), with confirmation prompts and active-job guards.

---

## Screenshots / Walkthrough

### Workspace Modes

| | |
| :--- | :--- |
| ![AVC Workspace](Screenshots/Workspace_avc.png) | ![ATCC Workspace](Screenshots/Workspace_atcc.png) |
| **AVC Workspace** — bounding boxes, persistent track IDs, and the extraction panel. | **ATCC Workspace** — ATCC project view with its own model and classes. |

### Batch Processing

![Batch queue for running and managing multiple video extraction jobs](Screenshots/Batch_Queue.png)

*Batch Queue — queue, monitor, pause/resume, stop, and remove extraction jobs.*

### Review & Annotation Workflow

| | | |
| :--- | :--- | :--- |
| ![Frame-by-frame review](Screenshots/Review_Frame.png) | ![Review task management](Screenshots/Review_task.png) | ![Work distribution across reviewers](Screenshots/Review_Work%20distribution.png) |
| **Review Frame** — frame-by-frame accept/reject and label editing. | **Review Tasks** — share frames with reviewers and reassign unfinished work. | **Work Distribution** — progress across reviewers. |

### Dataset Export

![Dataset & export options](Screenshots/Dataset_Export.png)

*Dataset & Export — split statistics, export preview, and versioned Roboflow-style dataset downloads.*

### Settings & Model Configuration

| | | |
| :--- | :--- | :--- |
| ![Load custom YOLO models](Screenshots/Load_Custom_models.png) | ![Extraction parameters and filtering controls](Screenshots/Extraction_parameter.png) | ![Target vehicle class selection](Screenshots/Class%20selection.png) |
| **Custom Models** — load weights such as `surveyv5.pt` per project. | **Extraction Parameters** — thresholds, cooldown, dedup, and filtering controls. | **Class Selection** — choose target vehicle classes to detect and save. |

---

## Tech Stack & Project Structure

- **Backend:** Python 3.11, FastAPI, Uvicorn, OpenCV (`opencv-python-headless`), NumPy, Ultralytics (YOLO / RT-DETR), SQLite, PyYAML, `imageio-ffmpeg`
- **Frontend:** Next.js 15, React 19, TypeScript, Tailwind CSS, Lucide icons
- **Tracking:** OC-SORT with pure-NumPy Hungarian assignment (no SciPy dependency)

```text
.
├── input/                          # Default input videos (subfolders included)
├── output/                         # Default datasets, manual saves, and exports
├── fe/                             # Python virtual environment (created during setup)
└── webapp/
    ├── start.ps1                   # One-command Windows launcher (backend + production frontend)
    ├── docker-compose.yml          # Backend-only Docker deployment (NVIDIA GPU)
    ├── backend/
    │   ├── requirements.txt        # Python dependencies
    │   ├── config.json             # Saved settings (created on first run)
    │   ├── app_state.db            # SQLite: jobs, frames, reviews, accounts, logs
    │   ├── models/                 # Model weights: avc.pt, surveyv5.pt, custom .pt
    │   ├── preview_cache/          # Browser-playable preview copies (safe to delete)
    │   └── app/
    │       ├── main.py             # FastAPI app, extraction & dataset endpoints
    │       ├── serve.py            # Frontend-bundled server launcher (port 8000)
    │       ├── tasks.py            # Extraction worker, frame decision pipeline
    │       ├── core/               # config, db, tracking (OC-SORT), yolo_service, job_store
    │       └── api/                # Auth/users, review tasks, frames, datasets
    └── frontend/                   # Next.js app
        ├── package.json
        └── src/
            ├── app/                # workspace, batch-queue, review, dashboard, settings, logs
            ├── components/         # video player, navigation, UI primitives
            └── lib/                # API client, box-tracks, helpers
```

---

## Prerequisites & Installation

### Prerequisites

- **Windows** (or Docker with NVIDIA Container Toolkit), **Python 3.11**, and **Node.js 18+** with npm
- An **NVIDIA GPU with CUDA** is required by default for model inference (CPU fallback can be enabled in Settings); **~3.4 GB free committed memory** is needed to load the model
- Model weights (`.pt`) for your YOLO / RT-DETR models

### 1. Create the Python environment and install backend dependencies

From the repository root:

```powershell
py -3.11 -m venv fe
& ".\fe\Scripts\python.exe" -m pip install --upgrade pip
& ".\fe\Scripts\python.exe" -m pip install -r webapp\backend\requirements.txt
```

For CUDA GPU acceleration, install the CUDA 12.8 PyTorch wheels after `requirements.txt` instead of PyPI's CPU-only wheel:

```powershell
& ".\fe\Scripts\python.exe" -m pip install "torch==2.11.0+cu128" "torchvision==0.26.0+cu128" --index-url https://download.pytorch.org/whl/cu128
```

Verify GPU availability after startup via `/api/system/hardware` (`cuda_available: true`).

### 2. Install frontend dependencies

```powershell
cd webapp\frontend
npm install
cd ..\..
```

### 3. Add videos and model weights

- Put source videos in `input/` (subfolders are included). Supported extensions: `.mp4`, `.avi`, `.mov`, `.mkv`, `.m4v`, `.webm`, `.ts`, `.m2ts`.
- Place model weights in `webapp/backend/models/`. Defaults are `avc.pt` for **AVC** and `surveyv5.pt` for **ATCC**; you can also browse to custom weights in **Settings → Models** or change the input/output folders in **Workspace → Folders**.

### 4. Start the app

One command builds the production frontend when needed and runs both backend and frontend (Ctrl+C stops both):

```powershell
powershell -ExecutionPolicy Bypass -File "webapp\start.ps1"
```

Open **http://localhost:3000**. The first visit asks you to create the admin account (only allowed from the machine running the app).

For development, start the parts separately:

```powershell
# Terminal 1 — backend (port 8000)
cd webapp\backend
& "..\..\fe\Scripts\python.exe" -m app.serve

# Terminal 2 — frontend (port 3000)
cd webapp\frontend
npm run dev
```

**Docker (backend only; requires NVIDIA Container Toolkit):**

```powershell
cd webapp
docker compose up --build
```

---

## Usage Guide

1. **Add a video** — copy videos into `input/` (or a subfolder) and open **Workspace**. The dropdown refreshes automatically; use the trash button beside it to remove the selected video from the input folder.
2. **Configure model, parameters, and classes** — in **Settings**, load the model weights for the active project (`AVC` or `ATCC`), set confidence, frame step, blur threshold, cooldown, deduplication, caps, and split ratios, and select the target vehicle classes. Use **Settings → Models** for custom weights like `surveyv5.pt`.
3. **Run or queue extraction** — in **Workspace**, pick a video and press **Play**. Detections with persistent `#ID` labels appear live, and in **AI mode** extraction starts; **Manual** mode shows boxes without saving frames. Playing another video while a job runs queues it in **Batch Queue**, where jobs run one at a time and can be paused, resumed, stopped, or deleted (with confirmation and active-job protection).
4. **Review frames** — in **Review**, create review tasks, share pending frames across reviewers, and accept, reject, or edit labels frame-by-frame. Reviewers only see their assigned frames; admins can manage people and tasks in **Review → People / Tasks**.
5. **Export the dataset** — in **Dataset & export**, preview counts and splits, then export accepted (or all) frames as a versioned Roboflow-style folder and `.zip` (`dataset_version`, configurable `split_ratio`). Extraction runs also write per-run folders under `output/` with `train/valid/test` images and normalized YOLO labels, `data.yaml`, `annotations.json`, and optional `annotations.coco.json`.

### How auto extraction decides

Every Nth frame (`frame_step`) passes these checks in order; the first failure becomes the skip reason:

`class/confidence → min vehicles → blur → cooldown → dedup → per-class caps → save`

- Frames that fail the first two checks but contain a detection in the low-confidence range take an active-learning path and are saved as `ai_low_confidence`.
- Cooldown and dedup compare against *saved* frames; dedup distance is Hamming distance (0–64 bits) of dHash or pHash.
- Settings are copied into a job when it starts; use **Apply to current job** in Settings to update a running job.
- Job states: `queued`, `running`, `paused`, `completed`, `failed`, `cancelled` (shown as Stopped), stored in SQLite.

### Output layout

```text
output/
├── <video>_<YYYYMMDD_HHMMSS>/     # One folder per extraction run
│   ├── train/images  train/labels
│   ├── valid/images  valid/labels
│   ├── test/images   test/labels
│   ├── data.yaml
│   ├── annotations.json
│   └── annotations.coco.json      # When COCO export is enabled
├── manual/<project>/<video>/      # Frames saved with Save frame
└── exports/<project>/             # Combined datasets from Dataset & export (folder + .zip)
```

### Network & accounts

- Reviewers on your LAN open `http://<IP of this computer>:3000` (allow port 3000 in Windows Firewall; port 8000 is not needed). Set `CORS_ORIGINS` if accessing from another host. The connection is unencrypted — do not expose these ports to the internet; use a VPN or HTTPS proxy.
- Admin tools: **Review → People** to add/disable users and reset passwords; run `& ".\fe\Scripts\python.exe" -m app.reset_password <username>` from `webapp\backend` if locked out.
- Backend tests: `& "..\..\fe\Scripts\python.exe" -m pytest tests` from `webapp\backend`.
