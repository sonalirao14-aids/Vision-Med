from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

from flask import current_app, g


BLINDNESS_OPTIONS = [
    "Low Vision",
    "Moderate Visual Impairment",
    "Severe Visual Impairment",
    "Total Blindness",
    "Partial Vision Loss",
    "Color Blindness",
    "Other",
]

MEDICAL_HISTORY_OPTIONS = [
    "Diabetes",
    "High BP",
    "Heart Disease",
    "Asthma",
    "Kidney Disease",
    "Thyroid Disorder",
    "Arthritis",
    "Neurological Disorder",
    "Allergies",
    "Other",
]


SCHEMA = """
CREATE TABLE IF NOT EXISTS patients (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    full_name TEXT NOT NULL,
    age INTEGER,
    gender TEXT,
    dob TEXT,
    address TEXT,
    blood_group TEXT,
    language TEXT,
    profile_photo TEXT,
    blindness_grade TEXT,
    blindness_other TEXT,
    medical_history TEXT,
    medical_other TEXT,
    allergies_notes TEXT,
    caregiver_notes TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS medicines (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    patient_id INTEGER NOT NULL,
    medicine_name TEXT NOT NULL,
    dosage TEXT NOT NULL,
    food_timing TEXT,
    frequency TEXT,
    reminder_time TEXT,
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (patient_id) REFERENCES patients(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    patient_id INTEGER NOT NULL,
    medicine_id INTEGER NOT NULL,
    scheduled_for TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    taken_at TEXT,
    notes TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (patient_id) REFERENCES patients(id) ON DELETE CASCADE,
    FOREIGN KEY (medicine_id) REFERENCES medicines(id) ON DELETE CASCADE,
    UNIQUE (medicine_id, scheduled_for)
);

CREATE TABLE IF NOT EXISTS emergency_contacts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    patient_id INTEGER NOT NULL,
    contact_type TEXT NOT NULL,
    name TEXT NOT NULL,
    relation TEXT,
    phone TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (patient_id) REFERENCES patients(id) ON DELETE CASCADE
);
"""


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def close_db(_error=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    database_path = Path(current_app.config["DATABASE"])
    database_path.parent.mkdir(parents=True, exist_ok=True)
    db = get_db()
    db.executescript(SCHEMA)
    db.commit()


def init_app(app):
    app.teardown_appcontext(close_db)


def inflate_patient(row):
    if row is None:
        return None
    patient = dict(row)
    patient["medical_history"] = json.loads(patient.get("medical_history") or "[]")
    patient["blindness_display"] = (
        patient["blindness_other"]
        if patient.get("blindness_grade") == "Other" and patient.get("blindness_other")
        else patient.get("blindness_grade")
    )
    return patient


def inflate_rows(rows):
    return [dict(row) for row in rows]


def create_patient(patient_payload: dict, medicines: list[dict], contacts: list[dict]) -> int:
    db = get_db()
    cursor = db.execute(
        """
        INSERT INTO patients (
            full_name, age, gender, dob, address, blood_group, language,
            profile_photo, blindness_grade, blindness_other, medical_history,
            medical_other, allergies_notes, caregiver_notes
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            patient_payload["full_name"],
            patient_payload.get("age"),
            patient_payload.get("gender"),
            patient_payload.get("dob"),
            patient_payload.get("address"),
            patient_payload.get("blood_group"),
            patient_payload.get("language"),
            patient_payload.get("profile_photo"),
            patient_payload.get("blindness_grade"),
            patient_payload.get("blindness_other"),
            json.dumps(patient_payload.get("medical_history", [])),
            patient_payload.get("medical_other"),
            patient_payload.get("allergies_notes"),
            patient_payload.get("caregiver_notes"),
        ),
    )
    patient_id = cursor.lastrowid

    for medicine in medicines:
        db.execute(
            """
            INSERT INTO medicines (
                patient_id, medicine_name, dosage, food_timing, frequency, reminder_time
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                patient_id,
                medicine["medicine_name"],
                medicine["dosage"],
                medicine["food_timing"],
                medicine["frequency"],
                medicine["reminder_time"],
            ),
        )

    for contact in contacts:
        if not contact.get("name") or not contact.get("phone"):
            continue
        db.execute(
            """
            INSERT INTO emergency_contacts (patient_id, contact_type, name, relation, phone)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                patient_id,
                contact["contact_type"],
                contact["name"],
                contact["relation"],
                contact["phone"],
            ),
        )

    db.commit()
    ensure_logs_for_patient(patient_id)
    return patient_id


def get_patient(patient_id: int | None = None):
    db = get_db()
    if patient_id:
        row = db.execute("SELECT * FROM patients WHERE id = ?", (patient_id,)).fetchone()
    else:
        row = db.execute("SELECT * FROM patients ORDER BY id DESC LIMIT 1").fetchone()
    return inflate_patient(row)


def get_patient_count() -> int:
    row = get_db().execute("SELECT COUNT(*) AS count FROM patients").fetchone()
    return row["count"] if row else 0


def get_patient_switcher() -> list[dict]:
    rows = get_db().execute(
        """
        SELECT id, full_name, blindness_grade, blindness_other
        FROM patients
        ORDER BY id DESC
        LIMIT 8
        """
    ).fetchall()
    patients = []
    for row in rows:
        patient = dict(row)
        patient["blindness_display"] = (
            patient["blindness_other"]
            if patient["blindness_grade"] == "Other" and patient["blindness_other"]
            else patient["blindness_grade"]
        )
        patients.append(patient)
    return patients


def get_medicines(patient_id: int) -> list[dict]:
    rows = get_db().execute(
        """
        SELECT *
        FROM medicines
        WHERE patient_id = ? AND active = 1
        ORDER BY reminder_time ASC, medicine_name ASC
        """,
        (patient_id,),
    ).fetchall()
    return inflate_rows(rows)


def get_contacts(patient_id: int) -> dict[str, dict]:
    rows = get_db().execute(
        "SELECT * FROM emergency_contacts WHERE patient_id = ? ORDER BY contact_type ASC",
        (patient_id,),
    ).fetchall()
    contacts = {}
    for row in rows:
        contact = dict(row)
        contacts[contact["contact_type"]] = contact
    return contacts


def ensure_logs_for_patient(patient_id: int, days_back: int = 6, days_ahead: int = 1):
    patient = get_patient(patient_id)
    if not patient:
        return

    db = get_db()
    medicines = get_medicines(patient_id)
    if not medicines:
        return

    created_at = datetime.fromisoformat(patient["created_at"].replace(" ", "T"))
    start_date = max(created_at.date(), (datetime.now().date() - timedelta(days=days_back)))
    end_date = datetime.now().date() + timedelta(days=days_ahead)

    current_date = start_date
    while current_date <= end_date:
        for medicine in medicines:
            reminder_time = medicine.get("reminder_time") or "09:00"
            scheduled_for = f"{current_date.isoformat()}T{reminder_time}"
            db.execute(
                """
                INSERT OR IGNORE INTO logs (patient_id, medicine_id, scheduled_for, status)
                VALUES (?, ?, ?, 'pending')
                """,
                (patient_id, medicine["id"], scheduled_for),
            )
        current_date += timedelta(days=1)

    missed_cutoff = (datetime.now() - timedelta(minutes=60)).isoformat(timespec="minutes")
    db.execute(
        """
        UPDATE logs
        SET status = 'missed'
        WHERE patient_id = ? AND status = 'pending' AND scheduled_for < ?
        """,
        (patient_id, missed_cutoff),
    )
    db.commit()


def get_next_due(patient_id: int):
    ensure_logs_for_patient(patient_id)
    db = get_db()
    now = datetime.now().isoformat(timespec="minutes")
    row = db.execute(
        """
        SELECT l.*, m.medicine_name, m.dosage, m.food_timing, m.frequency
        FROM logs l
        JOIN medicines m ON m.id = l.medicine_id
        WHERE l.patient_id = ? AND l.status = 'pending' AND l.scheduled_for <= ?
        ORDER BY l.scheduled_for ASC
        LIMIT 1
        """,
        (patient_id, now),
    ).fetchone()
    if row:
        return dict(row)

    row = db.execute(
        """
        SELECT l.*, m.medicine_name, m.dosage, m.food_timing, m.frequency
        FROM logs l
        JOIN medicines m ON m.id = l.medicine_id
        WHERE l.patient_id = ? AND l.status = 'pending'
        ORDER BY l.scheduled_for ASC
        LIMIT 1
        """,
        (patient_id,),
    ).fetchone()
    return dict(row) if row else None


def get_today_logs(patient_id: int) -> list[dict]:
    ensure_logs_for_patient(patient_id)
    rows = get_db().execute(
        """
        SELECT l.*, m.medicine_name, m.dosage, m.food_timing, m.frequency
        FROM logs l
        JOIN medicines m ON m.id = l.medicine_id
        WHERE l.patient_id = ? AND date(l.scheduled_for) = date('now', 'localtime')
        ORDER BY l.scheduled_for ASC
        """,
        (patient_id,),
    ).fetchall()
    return inflate_rows(rows)


def get_due_reminders(patient_id: int) -> list[dict]:
    ensure_logs_for_patient(patient_id)
    upper_bound = datetime.now().isoformat(timespec="minutes")
    lower_bound = (datetime.now() - timedelta(minutes=30)).isoformat(timespec="minutes")
    rows = get_db().execute(
        """
        SELECT l.id, l.scheduled_for, m.medicine_name, m.dosage
        FROM logs l
        JOIN medicines m ON m.id = l.medicine_id
        WHERE l.patient_id = ?
          AND l.status = 'pending'
          AND l.scheduled_for BETWEEN ? AND ?
        ORDER BY l.scheduled_for ASC
        """,
        (patient_id, lower_bound, upper_bound),
    ).fetchall()
    return inflate_rows(rows)


def mark_log_taken(log_id: int):
    db = get_db()
    taken_at = datetime.now().isoformat(timespec="minutes")
    db.execute(
        """
        UPDATE logs
        SET status = 'taken', taken_at = ?
        WHERE id = ?
        """,
        (taken_at, log_id),
    )
    db.commit()
    row = db.execute("SELECT taken_at FROM logs WHERE id = ?", (log_id,)).fetchone()
    return dict(row) if row else None


def get_log_details(log_id: int):
    row = get_db().execute(
        """
        SELECT l.id, l.scheduled_for, l.status, m.medicine_name, m.dosage
        FROM logs l
        JOIN medicines m ON m.id = l.medicine_id
        WHERE l.id = ?
        """,
        (log_id,),
    ).fetchone()
    return dict(row) if row else None


def get_dashboard_snapshot(patient_id: int) -> dict:
    patient = get_patient(patient_id)
    medicines = get_medicines(patient_id)
    contacts = get_contacts(patient_id)
    today_logs = get_today_logs(patient_id)
    next_due = get_next_due(patient_id)

    completed = sum(log["status"] == "taken" for log in today_logs)
    missed = sum(log["status"] == "missed" for log in today_logs)
    pending = sum(log["status"] == "pending" for log in today_logs)

    return {
        "patient": patient,
        "medicines": medicines,
        "contacts": contacts,
        "today_logs": today_logs,
        "next_due": next_due,
        "today_completed_count": completed,
        "missed_count": missed,
        "pending_count": pending,
    }


def get_analytics_snapshot(patient_id: int) -> dict:
    ensure_logs_for_patient(patient_id)
    db = get_db()
    now = datetime.now()
    start_date = now.date() - timedelta(days=6)

    rows = db.execute(
        """
        SELECT l.*, m.medicine_name
        FROM logs l
        JOIN medicines m ON m.id = l.medicine_id
        WHERE l.patient_id = ?
          AND date(l.scheduled_for) >= ?
          AND date(l.scheduled_for) <= ?
        ORDER BY l.scheduled_for ASC
        """,
        (patient_id, start_date.isoformat(), now.date().isoformat()),
    ).fetchall()
    logs = inflate_rows(rows)

    total_due = sum(datetime.fromisoformat(log["scheduled_for"]) <= now for log in logs)
    on_time = 0
    missed = 0
    weekly_labels = []
    weekly_scores = []

    for day_offset in range(7):
        day = start_date + timedelta(days=day_offset)
        label = day.strftime("%a")
        daily_logs = [log for log in logs if log["scheduled_for"].startswith(day.isoformat())]
        due_logs = [log for log in daily_logs if datetime.fromisoformat(log["scheduled_for"]) <= now]
        taken_logs = []
        for log in due_logs:
            if log["status"] == "missed":
                missed += 1
            if log["status"] == "taken" and log.get("taken_at"):
                taken_logs.append(log)
                scheduled = datetime.fromisoformat(log["scheduled_for"])
                taken_at = datetime.fromisoformat(log["taken_at"])
                if taken_at <= scheduled + timedelta(minutes=30):
                    on_time += 1

        completion = round((len(taken_logs) / len(due_logs)) * 100, 1) if due_logs else 0
        weekly_labels.append(label)
        weekly_scores.append(completion)

    taken_total = sum(log["status"] == "taken" for log in logs)
    pending_total = sum(log["status"] == "pending" for log in logs)
    on_time_percent = round((on_time / total_due) * 100, 1) if total_due else 0

    return {
        "on_time_percent": on_time_percent,
        "missed_doses": missed,
        "taken_total": taken_total,
        "pending_total": pending_total,
        "weekly_labels": weekly_labels,
        "weekly_scores": weekly_scores,
        "status_breakdown": {
            "Taken": taken_total,
            "Missed": missed,
            "Pending": pending_total,
        },
    }
