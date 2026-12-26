# AVC/ATCC Frame Extraction

Plays traffic videos, detects vehicles with a YOLO/RT-DETR model and saves useful frames as a Roboflow-style dataset.

- `frontend/`: Next.js, TypeScript, Tailwind
- `backend/`: FastAPI, OpenCV, Ultralytics, SQLite. Extraction runs inside the API process and shares its model with the preview.

## Use
1. Put videos in the **input folder** (`E:\frame extraction script\input` by default; subfolders are included).
2. Open Workspace, pick a video and press **Play**. Detection boxes appear by themselves, and in **AI mode** extraction of that video starts too. In **Manual**, Play shows the video with boxes and extracts nothing.
3. Results appear in the **output folder** (`E:\frame extraction script\output` by default).

Both folders can be changed in Workspace > Folders. Empty a field to go back to its default.

Play continues a paused job, and never repeats a video that was already extracted or stopped; use **Extract again** for that. Playing a second video while a job runs puts it in the queue. Jobs run one at a time.

The sun or moon button next to your name switches between light and dark mode. Until you use it, the app follows the Windows setting. Each browser remembers its own choice.

## Start (Windows)
Everything with one command (builds the frontend when it changed; Ctrl+C stops both):
```powershell
powershell -ExecutionPolicy Bypass -File "E:\frame extraction script\webapp\start.ps1"
```
This uses the production frontend, about 90 MB instead of 750 MB for `npm run dev`. Or start the parts yourself, for development:

Backend:
```powershell
Set-Location "E:\frame extraction script\webapp\backend"
& "..\..\fe\Scripts\python.exe" -m app.serve
```
Frontend, in a second terminal (`npm install` once):
```powershell
Set-Location "E:\frame extraction script\webapp\frontend"
npm run dev
```
Open http://localhost:3000. Redis and Celery are no longer used.

`app.serve` refuses to start if port 8000 is taken. Use `--reload` only while editing backend code: each restart pauses the running job.

Tests: `& "..\..\fe\Scripts\python.exe" -m pytest tests` from `backend/`.

Docker (backend only, needs NVIDIA Container Toolkit): `docker compose up --build` in `webapp/`.

## People and shared review
The first visit asks you to create the admin account; this works only on the computer that runs the app. Everyone signs in from then on.

- **Review > People**: add people with a temporary password, which they replace at the first sign-in. Reset passwords or turn accounts off here; what a person reviewed is kept.
- **Review > Tasks**: choose videos and people and press Share frames. Pending frames are split evenly in consecutive blocks, so nobody gets the same frame. Give unfinished frames to someone else, or stop a task to unassign them.
- **Reviewers** see only their own frames and nothing else of the app. **Admins** can do everything.

Reviewers on your network open `http://<IP address of this computer>:3000`. Windows Firewall must allow port 3000; they do not need port 8000. The connection is not encrypted, so do not open these ports to the internet; use a VPN or an HTTPS proxy for people elsewhere.

Locked out: run `& "..\..\fe\Scripts\python.exe" -m app.reset_password <username>` in `backend/`.

## Output folder
```
output/
  <video>_<YYYYMMDD_HHMMSS>/     one folder per extraction run
    train/images  train/labels
    valid/images  valid/labels
    test/images   test/labels
    data.yaml                    class names and split folders
    annotations.json             settings, model and detections of every saved frame
    annotations.coco.json        when COCO export is on
  manual/<project>/<video>/      frames saved with Save frame
  exports/<project>/             combined datasets from Dataset & export, as folder and .zip
```
- Images are the untouched video frames. Labels are `class_id x_center y_center width height`, normalised.
- Within a run the split (default 70/20/10) is chosen per 10 seconds of video, so near-identical frames stay in the same split. Short clips can leave valid or test empty.
- Dataset & export combines all videos of a project and puts each video entirely in one split. Prefer it for training: it leaks nothing between splits.
- Edits made in Review change the label file and the database. `annotations.json` keeps what the model detected.

## How auto extraction decides
Every Nth frame (frame step) goes through these checks in order; the first failure is counted as the skip reason:
class/confidence -> min vehicles -> blur -> cooldown -> dedup -> per-class caps -> save.

- Frames that fail the first two checks but contain a detection inside the low-confidence range take a separate active-learning path. They pass the same later checks and are saved as `ai_low_confidence`.
- Cooldown and dedup compare against *saved* frames. Dedup distance is the number of differing bits (0-64) in dHash or pHash; lower saves more.
- Caps count saved frames containing a class, per video. 0 means unlimited.
- Settings are copied into the job when it starts. Later changes need "Apply to current job" in Settings.
- Job states: queued, running, paused, completed, failed, cancelled (shown as Stopped). They are stored in SQLite. A job that was running when the server stopped becomes paused.

## Preview
H.264 videos in other containers (MKV, TS, ...) are repackaged as MP4 without re-encoding, which takes seconds. Other codecs get an encoded 1280px copy, on the GPU when possible; until it is ready the preview runs frame by frame. Copies are in `backend/preview_cache/` (safe to delete; the newest 5 are kept). Extraction always reads the original file.

Frame N is the frame shown at N / fps seconds. Recordings of live streams have gaps, so some numbers do not exist; the next existing frame is used.

## Network
The Next.js proxy (`/api/*`) carries JSON calls and review images. Video, uploads and event streams go straight to port 8000. To open the app from another computer, allow its address, e.g. `CORS_ORIGINS=http://192.168.1.20:3000,http://localhost:3000,http://127.0.0.1:3000`.

## GPU
- Install the CUDA 12.8 wheels in `fe` after `requirements.txt`, instead of PyPI's CPU-only wheel:
  ```powershell
  & "E:\frame extraction script\fe\Scripts\python.exe" -m pip install "torch==2.11.0+cu128" "torchvision==0.26.0+cu128" --index-url https://download.pytorch.org/whl/cu128
  ```
- `/api/system/hardware` should report `cuda_available: true`. Without CUDA, extraction is blocked unless CPU fallback is allowed in Settings.

## Memory
- The backend starts with about 50 MB. The model loads when the page is opened and brings it to about 3 GB, mostly PyTorch and CUDA.
- If less than 3.4 GB is free, the model is not loaded: the page says so and tries again by itself. The rest of the app keeps working.
- What counts on Windows is *committed* memory (Task Manager > Performance > Memory), not free RAM. Large programs such as a local LLM use it up.

## App data
`backend/config.json` (settings), `backend/app_state.db` (jobs, frames, reviews, accounts, logs), `backend/models/` (weights).
