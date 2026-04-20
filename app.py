from __future__ import annotations

from datetime import datetime
from pathlib import Path

from flask import Flask, flash, jsonify, redirect, render_template, request, url_for
from werkzeug.utils import secure_filename

from models.medicine_classifier import MedicineVerifier
from utils.database import (
    MEDICAL_HISTORY_OPTIONS,
    BLINDNESS_OPTIONS,
    create_patient,
    get_analytics_snapshot,
    get_dashboard_snapshot,
    get_due_reminders,
    get_log_details,
    get_patient,
    get_patient_count,
    get_patient_switcher,
    init_app as init_database_app,
    init_db,
    mark_log_taken,
)
from utils.reminders import build_day_summary, build_reminder_text, generate_audio


BASE_DIR = Path(__file__).resolve().parent
PROFILE_UPLOAD_FOLDER = BASE_DIR / "static" / "uploads" / "profiles"
SCANNER_UPLOAD_FOLDER = BASE_DIR / "static" / "uploads" / "scanner"
AUDIO_FOLDER = BASE_DIR / "static" / "audio"


app = Flask(__name__)
app.config["SECRET_KEY"] = "visionmed-accessibility-platform"
app.config["DATABASE"] = BASE_DIR / "database.db"
app.config["MAX_CONTENT_LENGTH"] = 8 * 1024 * 1024
app.config["PROFILE_UPLOAD_FOLDER"] = PROFILE_UPLOAD_FOLDER
app.config["SCANNER_UPLOAD_FOLDER"] = SCANNER_UPLOAD_FOLDER
app.config["AUDIO_FOLDER"] = AUDIO_FOLDER

init_database_app(app)

for folder in (PROFILE_UPLOAD_FOLDER, SCANNER_UPLOAD_FOLDER, AUDIO_FOLDER):
    folder.mkdir(parents=True, exist_ok=True)

verifier = MedicineVerifier()


LANGUAGE_OPTIONS = [
    "English",
    "Hindi",
    "Tamil",
    "Telugu",
    "Kannada",
    "Malayalam",
    "Marathi",
    "Bengali",
    "Gujarati",
    "Punjabi",
]

GENDER_OPTIONS = ["Female", "Male", "Non-binary", "Prefer not to say"]
BLOOD_GROUP_OPTIONS = ["A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-"]
FOOD_TIMING_OPTIONS = ["Before Food", "After Food", "With Food", "Any Time"]
FREQUENCY_OPTIONS = ["Once Daily", "Twice Daily", "Thrice Daily", "Weekly", "As Needed"]


def save_uploaded_file(file_storage, target_folder: Path) -> str | None:
    if not file_storage or not file_storage.filename:
        return None

    timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
    safe_name = secure_filename(file_storage.filename)
    if not safe_name:
        return None

    saved_name = f"{timestamp}_{safe_name}"
    destination = target_folder / saved_name
    file_storage.save(destination)
    return destination.relative_to(BASE_DIR / "static").as_posix()


def parse_medicine_rows(form) -> list[dict]:
    medicines: list[dict] = []

    names = form.getlist("medicine_name[]")
    dosages = form.getlist("dosage[]")
    food_timings = form.getlist("food_timing[]")
    frequencies = form.getlist("frequency[]")
    reminder_times = form.getlist("reminder_time[]")

    for name, dosage, food_timing, frequency, reminder_time in zip(
        names, dosages, food_timings, frequencies, reminder_times
    ):
        clean_name = name.strip()
        clean_dosage = dosage.strip()
        if not clean_name or not clean_dosage:
            continue

        medicines.append(
            {
                "medicine_name": clean_name,
                "dosage": clean_dosage,
                "food_timing": food_timing.strip() or "Any Time",
                "frequency": frequency.strip() or "Once Daily",
                "reminder_time": reminder_time.strip() or "09:00",
            }
        )

    return medicines


@app.context_processor
def inject_layout_data():
    return {
        "patient_switcher": get_patient_switcher(),
        "year_now": datetime.now().year,
    }


@app.template_filter("pretty_datetime")
def pretty_datetime(value: str | None) -> str:
    if not value:
        return "Not scheduled"
    dt = datetime.fromisoformat(value)
    return dt.strftime("%d %b %Y, %I:%M %p")


@app.template_filter("pretty_time")
def pretty_time(value: str | None) -> str:
    if not value:
        return "Not set"
    return datetime.strptime(value, "%H:%M").strftime("%I:%M %p")


@app.route("/")
def index():
    latest_patient = get_patient()
    return render_template(
        "index.html",
        patient_count=get_patient_count(),
        latest_patient=latest_patient,
    )


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        profile_photo = save_uploaded_file(
            request.files.get("profile_photo"), app.config["PROFILE_UPLOAD_FOLDER"]
        )

        blindness_grade = request.form.get("blindness_grade", "").strip()
        blindness_other = request.form.get("blindness_other", "").strip()
        medical_history = request.form.getlist("medical_history")
        medical_other = request.form.get("medical_other", "").strip()
        medicines = parse_medicine_rows(request.form)

        if not medicines:
            flash("Please add at least one medicine schedule before saving.", "danger")
            return redirect(url_for("register"))

        patient_payload = {
            "full_name": request.form.get("full_name", "").strip(),
            "age": request.form.get("age", type=int),
            "gender": request.form.get("gender", "").strip(),
            "dob": request.form.get("dob", "").strip(),
            "address": request.form.get("address", "").strip(),
            "blood_group": request.form.get("blood_group", "").strip(),
            "language": request.form.get("language", "").strip(),
            "profile_photo": profile_photo,
            "blindness_grade": blindness_grade,
            "blindness_other": blindness_other,
            "medical_history": medical_history,
            "medical_other": medical_other,
            "allergies_notes": request.form.get("allergies_notes", "").strip(),
            "caregiver_notes": request.form.get("caregiver_notes", "").strip(),
        }

        attendant_contact = {
            "contact_type": "attendant",
            "name": request.form.get("attendant_name", "").strip(),
            "relation": request.form.get("attendant_relation", "").strip(),
            "phone": request.form.get("attendant_phone", "").strip(),
        }
        emergency_contact = {
            "contact_type": "emergency",
            "name": request.form.get("emergency_name", "").strip(),
            "relation": request.form.get("emergency_relation", "").strip(),
            "phone": request.form.get("emergency_phone", "").strip(),
        }

        if not patient_payload["full_name"]:
            flash("Patient name is required.", "danger")
            return redirect(url_for("register"))

        patient_id = create_patient(patient_payload, medicines, [attendant_contact, emergency_contact])
        flash("Patient profile saved successfully.", "success")
        return redirect(url_for("dashboard", patient_id=patient_id))

    return render_template(
        "register.html",
        blindness_options=BLINDNESS_OPTIONS,
        medical_history_options=MEDICAL_HISTORY_OPTIONS,
        language_options=LANGUAGE_OPTIONS,
        gender_options=GENDER_OPTIONS,
        blood_group_options=BLOOD_GROUP_OPTIONS,
        food_timing_options=FOOD_TIMING_OPTIONS,
        frequency_options=FREQUENCY_OPTIONS,
    )


@app.route("/dashboard")
def dashboard():
    patient_id = request.args.get("patient_id", type=int)
    patient = get_patient(patient_id)
    if not patient:
        flash("Register a patient to unlock the dashboard.", "warning")
        return redirect(url_for("register"))

    snapshot = get_dashboard_snapshot(patient["id"])
    snapshot["voice_summary"] = build_day_summary(
        snapshot["patient"],
        snapshot["next_due"],
        snapshot["today_completed_count"],
        snapshot["missed_count"],
    )
    return render_template("dashboard.html", **snapshot)


@app.route("/scanner", methods=["GET", "POST"])
def scanner():
    patient_id = request.args.get("patient_id", type=int)
    patient = get_patient(patient_id)
    if not patient:
        flash("Register a patient before using the medicine scanner.", "warning")
        return redirect(url_for("register"))

    snapshot = get_dashboard_snapshot(patient["id"])
    medicines = snapshot["medicines"]
    scan_result = None
    uploaded_image = None
    scan_audio_url = None

    if request.method == "POST":
        medicine_id = request.form.get("medicine_id", type=int)
        image_file = request.files.get("medicine_image")
        expected = next((medicine for medicine in medicines if medicine["id"] == medicine_id), None)

        if not image_file or not image_file.filename:
            flash("Upload a medicine image to continue.", "danger")
            return redirect(url_for("scanner", patient_id=patient["id"]))

        saved_path = save_uploaded_file(image_file, app.config["SCANNER_UPLOAD_FOLDER"])
        uploaded_image = saved_path

        absolute_path = BASE_DIR / "static" / saved_path
        scan_result = verifier.verify(
            absolute_path,
            expected,
            medicines,
        )

        if scan_result and scan_result.voice_text:
            audio_name = f"scanner_{Path(saved_path).stem}.wav"
            audio_path = app.config["AUDIO_FOLDER"] / audio_name
            audio_ready = audio_path.exists() or generate_audio(scan_result.voice_text, audio_path)
            if audio_ready:
                scan_audio_url = url_for("static", filename=f"audio/{audio_name}")

    return render_template(
        "scanner.html",
        patient=patient,
        medicines=medicines,
        scan_result=scan_result,
        uploaded_image=uploaded_image,
        scan_audio_url=scan_audio_url,
    )


@app.route("/analytics")
def analytics():
    patient_id = request.args.get("patient_id", type=int)
    patient = get_patient(patient_id)
    if not patient:
        flash("Register a patient to see adherence analytics.", "warning")
        return redirect(url_for("register"))

    snapshot = get_analytics_snapshot(patient["id"])
    return render_template("analytics.html", patient=patient, analytics=snapshot)


@app.post("/api/logs/<int:log_id>/taken")
def api_mark_taken(log_id: int):
    updated = mark_log_taken(log_id)
    if not updated:
        return jsonify({"success": False, "message": "Log entry not found."}), 404

    return jsonify(
        {
            "success": True,
            "message": "Medicine marked as taken.",
            "taken_at": updated["taken_at"],
        }
    )


@app.get("/api/reminders")
def api_due_reminders():
    patient_id = request.args.get("patient_id", type=int)
    patient = get_patient(patient_id)
    if not patient:
        return jsonify({"reminders": []})

    reminders = get_due_reminders(patient["id"])
    payload = [
        {
            "id": reminder["id"],
            "medicine_name": reminder["medicine_name"],
            "dosage": reminder["dosage"],
            "scheduled_for": reminder["scheduled_for"],
            "text": build_reminder_text(reminder["medicine_name"], reminder["dosage"]),
        }
        for reminder in reminders
    ]
    return jsonify({"reminders": payload})


@app.get("/api/reminder-audio/<int:log_id>")
def api_reminder_audio(log_id: int):
    log_details = get_log_details(log_id)
    if not log_details:
        return jsonify({"audio_url": None, "text": None}), 404

    reminder_text = build_reminder_text(log_details["medicine_name"], log_details["dosage"])
    audio_name = f"reminder_{log_id}.wav"
    audio_path = app.config["AUDIO_FOLDER"] / audio_name

    audio_ready = audio_path.exists() or generate_audio(reminder_text, audio_path)
    audio_url = url_for("static", filename=f"audio/{audio_name}") if audio_ready else None

    return jsonify({"audio_url": audio_url, "text": reminder_text})


with app.app_context():
    init_db()


if __name__ == "__main__":
    app.run(debug=True)
