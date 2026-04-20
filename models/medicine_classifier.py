from __future__ import annotations

import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path

try:
    import easyocr
except ImportError:  # pragma: no cover - optional runtime dependency
    easyocr = None

try:
    import pytesseract
except ImportError:  # pragma: no cover - optional runtime dependency
    pytesseract = None

try:
    from PIL import Image, ImageFilter, ImageOps
except ImportError:  # pragma: no cover - optional runtime dependency
    Image = None
    ImageFilter = None
    ImageOps = None


def normalize_name(value: str) -> str:
    return "".join(character for character in value.lower() if character.isalnum())


def tokenize_text(value: str) -> list[str]:
    return [normalize_name(token) for token in re.split(r"[^a-zA-Z0-9]+", value.lower()) if len(normalize_name(token)) >= 3]


@dataclass
class ScanResult:
    status: str
    title: str
    message: str
    matched_name: str | None = None
    expected_name: str | None = None
    detected_text: str = ""
    detected_segments: list[str] = field(default_factory=list)
    ocr_engine: str | None = None
    confidence: float | None = None
    voice_text: str | None = None


class MedicineVerifier:
    """
    OCR-based medicine verification pipeline.
    It prefers EasyOCR when available and falls back to Tesseract via pytesseract.
    """

    def __init__(self, model_path: str | None = None):
        self.model_path = model_path
        self.loaded_model = None
        self.easyocr_error = None

    def load_model(self):
        """Lazily initialize the EasyOCR reader when the dependency is available."""
        if self.loaded_model is not None or easyocr is None or self.easyocr_error is not None:
            return self.loaded_model

        try:
            self.loaded_model = easyocr.Reader(["en"], gpu=False, verbose=False)
        except Exception as exc:  # pragma: no cover - runtime environment dependent
            self.easyocr_error = str(exc)
        return self.loaded_model

    def _prepare_tesseract_image(self, image_path: str | Path):
        if Image is None or ImageOps is None or ImageFilter is None:
            return None

        image = Image.open(image_path).convert("L")
        image = ImageOps.autocontrast(image)
        image = image.resize((image.width * 2, image.height * 2))
        image = image.filter(ImageFilter.SHARPEN)
        return image

    def _extract_text_easyocr(self, image_path: str | Path) -> tuple[list[str], str | None]:
        reader = self.load_model()
        if reader is None:
            return [], None

        results = reader.readtext(str(image_path), detail=1, paragraph=False)
        segments = [segment[1].strip() for segment in results if len(segment) > 1 and segment[1].strip()]
        return segments, "EasyOCR"

    def _extract_text_tesseract(self, image_path: str | Path) -> tuple[list[str], str | None]:
        if pytesseract is None:
            return [], None

        prepared_image = self._prepare_tesseract_image(image_path)
        if prepared_image is None:
            return [], None

        text = pytesseract.image_to_string(prepared_image, config="--psm 6")
        segments = [segment.strip() for segment in text.splitlines() if segment.strip()]
        return segments, "Tesseract OCR"

    def extract_text(self, image_path: str | Path) -> tuple[list[str], str | None, str | None]:
        last_error = None
        for extractor in (self._extract_text_easyocr, self._extract_text_tesseract):
            try:
                segments, engine_name = extractor(image_path)
            except Exception as exc:  # pragma: no cover - dependency/runtime dependent
                last_error = str(exc)
                continue

            if segments:
                return segments, engine_name, None

        if easyocr is None and pytesseract is None:
            return [], None, "No OCR dependency is installed yet."

        if self.easyocr_error and pytesseract is None:
            return [], None, self.easyocr_error

        if last_error:
            return [], None, last_error

        return [], None, "OCR could not read a medicine label from the uploaded image."

    def _score_candidate(self, candidate_name: str, candidate_dosage: str, detected_text: str) -> float:
        candidate_full = f"{candidate_name} {candidate_dosage}".strip()
        candidate_normalized = normalize_name(candidate_full)
        detected_normalized = normalize_name(detected_text)
        candidate_tokens = tokenize_text(candidate_full)
        detected_tokens = tokenize_text(detected_text)

        if not candidate_normalized or not detected_normalized:
            return 0.0

        if normalize_name(candidate_name) in detected_normalized:
            return 0.99

        full_ratio = SequenceMatcher(None, candidate_normalized, detected_normalized).ratio()
        token_hits = sum(token in detected_tokens for token in candidate_tokens)
        coverage = token_hits / len(candidate_tokens) if candidate_tokens else 0.0

        token_similarity = 0.0
        if candidate_tokens and detected_tokens:
            for candidate_token in candidate_tokens:
                token_similarity = max(
                    token_similarity,
                    max(SequenceMatcher(None, candidate_token, detected_token).ratio() for detected_token in detected_tokens),
                )

        return min(1.0, max(full_ratio * 0.7 + coverage * 0.3, token_similarity * 0.7 + coverage * 0.3))

    def _match_scheduled_medicine(self, detected_text: str, scheduled_medicines: list[dict]) -> tuple[dict | None, float]:
        best_match = None
        best_score = 0.0

        for medicine in scheduled_medicines:
            score = self._score_candidate(
                medicine.get("medicine_name", ""),
                medicine.get("dosage", ""),
                detected_text,
            )
            if score > best_score:
                best_score = score
                best_match = medicine

        return best_match, best_score

    def verify(
        self,
        image_path: str | Path,
        expected_medicine: dict | None,
        scheduled_medicines: list[dict],
    ) -> ScanResult:
        segments, engine_name, engine_error = self.extract_text(image_path)
        detected_text = " ".join(segments)
        expected_name = expected_medicine["medicine_name"] if expected_medicine else None

        if not detected_text:
            message = engine_error or "OCR could not detect readable text on the medicine strip."
            voice_text = "Medicine text could not be recognized. Please try again with better lighting and a closer image."
            return ScanResult(
                status="unknown",
                title="Medicine text not recognized.",
                message=message,
                matched_name=None,
                expected_name=expected_name,
                detected_text="",
                detected_segments=[],
                ocr_engine=engine_name,
                confidence=0.0,
                voice_text=voice_text,
            )

        best_match, best_score = self._match_scheduled_medicine(detected_text, scheduled_medicines)
        match_threshold = 0.58

        if best_match is None or best_score < match_threshold:
            voice_text = "Medicine text was detected, but it does not match any medicine in the current schedule."
            return ScanResult(
                status="unknown",
                title="No scheduled medicine match found.",
                message="Text was detected from the image, but none of the scheduled medicines matched strongly enough.",
                matched_name=None,
                expected_name=expected_name,
                detected_text=detected_text,
                detected_segments=segments,
                ocr_engine=engine_name,
                confidence=round(best_score, 2),
                voice_text=voice_text,
            )

        matched_name = best_match["medicine_name"]

        if expected_medicine and best_match["id"] != expected_medicine["id"]:
            voice_text = (
                f"Incorrect medicine detected. The strip appears to be {matched_name}, "
                f"not {expected_medicine['medicine_name']}."
            )
            return ScanResult(
                status="wrong",
                title="Incorrect medicine detected.",
                message=f"OCR matched this strip with {matched_name}, which does not match the selected scheduled medicine.",
                matched_name=matched_name,
                expected_name=expected_name,
                detected_text=detected_text,
                detected_segments=segments,
                ocr_engine=engine_name,
                confidence=round(best_score, 2),
                voice_text=voice_text,
            )

        voice_text = f"Correct medicine detected. {matched_name} matches the scheduled medicine."
        title = "Correct medicine detected." if expected_medicine else "Scheduled medicine detected."
        message = (
            f"OCR matched the uploaded strip with {matched_name} from the patient's SQLite schedule."
            if not expected_medicine
            else f"OCR matched the uploaded strip with {matched_name}, and it matches the selected medicine."
        )
        return ScanResult(
            status="correct",
            title=title,
            message=message,
            matched_name=matched_name,
            expected_name=expected_name,
            detected_text=detected_text,
            detected_segments=segments,
            ocr_engine=engine_name,
            confidence=round(best_score, 2),
            voice_text=voice_text,
        )
