from __future__ import annotations

from pathlib import Path

try:
    import pyttsx3
except ImportError:  # pragma: no cover - optional runtime dependency
    pyttsx3 = None


def build_reminder_text(medicine_name: str, dosage: str | None = None) -> str:
    dosage_text = f" {dosage}" if dosage else ""
    return f"Please take {medicine_name}{dosage_text} now."


def build_day_summary(patient: dict, next_due: dict | None, completed_count: int, missed_count: int) -> str:
    if next_due:
        next_medicine = f"{next_due['medicine_name']} at {next_due['scheduled_for'][-5:]}"
    else:
        next_medicine = "no pending medicine reminders for now"

    return (
        f"{patient['full_name']}, today's completed medicines are {completed_count}, "
        f"missed medicines are {missed_count}, and the next medicine is {next_medicine}."
    )


def generate_audio(text: str, output_path: str | Path) -> bool:
    if pyttsx3 is None:
        return False

    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)

    try:
        engine = pyttsx3.init()
        engine.setProperty("rate", 165)
        engine.setProperty("volume", 1.0)
        engine.save_to_file(text, str(output))
        engine.runAndWait()
        engine.stop()
    except Exception:
        return False

    return output.exists() and output.stat().st_size > 0
