"""
Flask web server for Agentic Product Studio.

State is kept in memory (single-user local tool). Generation runs in a
background thread; the browser polls /status to watch progress.
"""

from __future__ import annotations

import os
import threading
import uuid
from pathlib import Path

from dotenv import load_dotenv
from flask import Flask, jsonify, render_template, request, send_file

import csv_processor
import generator

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent
UPLOAD_DIR = BASE_DIR / "uploads"
CHECKPOINT_DIR = BASE_DIR / "checkpoints"
OUTPUT_DIR = BASE_DIR / "outputs"

for d in (UPLOAD_DIR, CHECKPOINT_DIR, OUTPUT_DIR):
    d.mkdir(exist_ok=True)

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 50 * 1024 * 1024  # 50 MB upload cap

# In-memory job registry. Keyed by job_id.
JOBS: dict[str, dict] = {}
JOBS_LOCK = threading.Lock()


def _get_job(job_id: str) -> dict | None:
    with JOBS_LOCK:
        return JOBS.get(job_id)


@app.get("/")
def index():
    return render_template("index.html")


@app.post("/upload")
def upload():
    """Accept a CSV/TSV, parse it, return preview data + a job_id."""
    if "file" not in request.files:
        return jsonify({"error": "no file uploaded"}), 400
    upload = request.files["file"]
    if not upload.filename:
        return jsonify({"error": "empty filename"}), 400

    job_id = uuid.uuid4().hex[:12]
    saved_path = UPLOAD_DIR / f"{job_id}_{Path(upload.filename).name}"
    upload.save(saved_path)

    try:
        df = csv_processor.read_table(saved_path)
    except Exception as e:
        return jsonify({"error": f"could not parse file: {e}"}), 400

    products = csv_processor.extract_products(df)
    preview = csv_processor.dataframe_to_preview(df, products)

    with JOBS_LOCK:
        JOBS[job_id] = {
            "id": job_id,
            "upload_path": str(saved_path),
            "original_filename": upload.filename,
            "products": products,
            "status": "ready",
            "progress": {"completed": 0, "total": len(products)},
            "last_event": None,
            "results": {},
            "error": None,
        }

    return jsonify({"job_id": job_id, **preview})


def _run_job(job_id: str) -> None:
    """Background worker: generate for every product and stream progress."""
    job = _get_job(job_id)
    if job is None:
        return

    def progress_cb(event: dict):
        # Only the main-generation "start" and "progress" events own the
        # progress-bar numbers. Post-processing events (title_correction_*,
        # field_consistency_*, name_preservation_*) carry their own counts
        # in fields like total_adjustments / total_fields_added — we ignore
        # those here so they don't overwrite the product total.
        with JOBS_LOCK:
            if event.get("type") in ("start", "progress"):
                if "completed" in event:
                    job["progress"]["completed"] = event["completed"]
                if "total" in event:
                    job["progress"]["total"] = event["total"]
            job["last_event"] = event

    checkpoint_path = CHECKPOINT_DIR / f"{job_id}.json"
    try:
        with JOBS_LOCK:
            job["status"] = "running"
        results = generator.run_generation(
            products=job["products"],
            checkpoint_path=checkpoint_path,
            progress_cb=progress_cb,
        )
        # Write outputs
        df = csv_processor.read_table(job["upload_path"])
        out_df = csv_processor.apply_results(df, results)
        import_path = OUTPUT_DIR / f"{job_id}_import.csv"
        review_path = OUTPUT_DIR / f"{job_id}_review.csv"
        csv_processor.write_import_csv(out_df, import_path)
        csv_processor.write_review_csv(job["products"], results, review_path)
        with JOBS_LOCK:
            job["results"] = results
            job["import_path"] = str(import_path)
            job["review_path"] = str(review_path)
            job["status"] = "done"
    except Exception as e:
        with JOBS_LOCK:
            job["status"] = "error"
            job["error"] = f"{type(e).__name__}: {e}"


@app.post("/generate/<job_id>")
def start_generation(job_id: str):
    job = _get_job(job_id)
    if job is None:
        return jsonify({"error": "unknown job_id"}), 404
    if job["status"] == "running":
        return jsonify({"error": "already running"}), 409

    with JOBS_LOCK:
        job["status"] = "starting"
        job["error"] = None

    t = threading.Thread(target=_run_job, args=(job_id,), daemon=True)
    t.start()
    return jsonify({"status": "starting"})


@app.get("/status/<job_id>")
def status(job_id: str):
    job = _get_job(job_id)
    if job is None:
        return jsonify({"error": "unknown job_id"}), 404

    results_view = []
    with JOBS_LOCK:
        for p in job["products"]:
            r = job["results"].get(p["row_index"])
            if r is None:
                results_view.append({
                    "handle": p["handle"],
                    "current_title": p["current_title"],
                    "agentic_title": "",
                    "title_len": 0,
                    "agentic_description": "",
                    "error": "",
                    "status": "pending",
                })
            else:
                title = r.get("title", "")
                results_view.append({
                    "handle": p["handle"],
                    "current_title": p["current_title"],
                    "agentic_title": title,
                    "title_len": len(title),
                    "agentic_description": r.get("description", ""),
                    "error": r.get("error", ""),
                    "status": "error" if r.get("error") else "done",
                })
        return jsonify({
            "status": job["status"],
            "progress": job["progress"],
            "last_event": job["last_event"],
            "error": job["error"],
            "results": results_view,
        })


@app.get("/download/<kind>/<job_id>")
def download(kind: str, job_id: str):
    job = _get_job(job_id)
    if job is None:
        return jsonify({"error": "unknown job_id"}), 404
    if kind not in ("import", "review"):
        return jsonify({"error": "invalid download kind"}), 400
    path_key = f"{kind}_path"
    path = job.get(path_key)
    if not path or not Path(path).exists():
        return jsonify({"error": f"{kind} file not ready"}), 404
    download_name = f"{Path(job['original_filename']).stem}_{kind}.csv"
    return send_file(path, as_attachment=True, download_name=download_name)


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5001"))
    app.run(host="0.0.0.0", port=port, debug=False)
