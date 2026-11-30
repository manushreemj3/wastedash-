"""
Backend Google Gemini Vision service for AI-powered waste segregation inspection.

Uses the official `google-genai` Python SDK and reads `GEMINI_API_KEY` and
`GEMINI_VISION_MODEL` exclusively from backend environment variables (.env).
Validates all model responses, never infers invisible contents, returns `uncertain`
for blurry/insufficient images, and handles API errors and rate limits gracefully.
"""

import io
import json
import logging
import os
import re
import time
from typing import Any, Dict, List, Optional, Tuple

from dotenv import load_dotenv
from PIL import Image, ImageStat, UnidentifiedImageError

load_dotenv()

logger = logging.getLogger(__name__)

DEFAULT_GEMINI_VISION_MODEL = "gemini-3.8-flash"
# Fast, reliable Flash models first for immediate failover when the primary model has a 503 spike
FALLBACK_FLASH_MODELS = (
    "gemini-3.5-flash",
    "gemini-3.5-flash-lite",
    "gemini-3.6-flash",
    "gemini-3.7-flash",
    "gemini-3.8-flash",
    "gemini-3.1-flash-lite",
)

# Short per-model cooldown (seconds) when a model returns 503/404 so subsequent calls don't stall
_MODEL_COOLDOWN_SECONDS = 180
_MODEL_COOLDOWN_UNTIL: Dict[str, float] = {}

MAX_IMAGE_BYTES = 10 * 1024 * 1024  # 10 MB
MAX_IMAGE_DIM = 1280
ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP"}
FORMAT_TO_MIME = {
    "JPEG": "image/jpeg",
    "PNG": "image/png",
    "WEBP": "image/webp",
}

VALID_STATUSES = {"confirmed", "not_detected", "uncertain"}
VALID_VIOLATION_CATEGORIES = {
    "mixed_waste",
    "wrong_bin_category",
    "contaminated_recyclables",
    "unwrapped_sanitary_waste",
    "hazardous_or_ewaste",
    "none",
    "uncertain",
}


def _get_gemini_config() -> Tuple[Optional[str], str]:
    """Read Gemini credentials strictly from backend environment variables."""
    load_dotenv()
    api_key = (os.getenv("GEMINI_API_KEY") or "").strip()
    model = (os.getenv("GEMINI_VISION_MODEL") or DEFAULT_GEMINI_VISION_MODEL).strip() or DEFAULT_GEMINI_VISION_MODEL
    return (api_key or None), model


def preprocess_and_validate_image(image_bytes: bytes) -> Tuple[bytes, str, Dict[str, Any]]:
    """
    Validate raw image bytes, verify integrity with Pillow, and downscale oversized
    images for fast, reliable Gemini Vision inference.

    Returns (processed_bytes, mime_type, metadata).
    Raises ValueError for invalid, empty, oversized, or unsupported images.
    """
    if not image_bytes or not isinstance(image_bytes, (bytes, bytearray)):
        raise ValueError("Empty or missing image data.")

    raw = bytes(image_bytes)
    if len(raw) > MAX_IMAGE_BYTES:
        raise ValueError("Image exceeds the 10 MB size limit.")

    try:
        with Image.open(io.BytesIO(raw)) as img:
            img_format = (img.format or "").upper()
            orig_w, orig_h = img.size
            img.verify()
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise ValueError("Invalid or corrupted image file. Please provide a valid JPG, PNG, or WEBP image.") from exc

    if img_format not in ALLOWED_FORMATS:
        raise ValueError(f"Unsupported image format '{img_format or 'unknown'}'. Allowed: JPG, PNG, WEBP.")

    if orig_w <= 0 or orig_h <= 0:
        raise ValueError("Invalid image dimensions.")

    # Re-open for optional resizing and basic visual clarity check
    with Image.open(io.BytesIO(raw)) as img:
        rgb = img.convert("RGB")
        # Quick low-variance check (e.g. completely blank / solid black / solid white frame)
        stat = ImageStat.Stat(rgb.convert("L"))
        luma_stddev = float(stat.stddev[0]) if stat.stddev else 0.0

        processed = raw
        mime_type = FORMAT_TO_MIME[img_format]
        out_w, out_h = orig_w, orig_h

        if max(orig_w, orig_h) > MAX_IMAGE_DIM:
            rgb.thumbnail((MAX_IMAGE_DIM, MAX_IMAGE_DIM), Image.Resampling.LANCZOS)
            out_w, out_h = rgb.size
            buf = io.BytesIO()
            rgb.save(buf, format="JPEG", quality=85, optimize=True)
            processed = buf.getvalue()
            mime_type = "image/jpeg"

    meta = {
        "format": img_format,
        "mime_type": mime_type,
        "width": out_w,
        "height": out_h,
        "size_kb": round(len(processed) / 1024, 1),
        "luma_stddev": round(luma_stddev, 2),
    }
    return processed, mime_type, meta


def _build_inspection_prompt(expected_waste_type: Optional[str] = None) -> str:
    expected_line = (
        f"Booked / expected waste category for this pickup: {expected_waste_type.strip()}.\n"
        if expected_waste_type and expected_waste_type.strip()
        else "Booked / expected waste category: Not specified (check general household segregation).\n"
    )

    return (
        "You are a strict household waste segregation visual inspector for WasteDash.\n"
        f"{expected_line}\n"
        "Household segregation standards:\n"
        "- Wet waste (Organic/Biodegradable): food scraps, fruit/vegetable peels, cooked leftovers, coffee grounds, eggshells, leaves. No plastics, foil, or sanitary items.\n"
        "- Dry waste (Recyclable): clean, dry cardboard, paper, rinsed plastic bottles/containers, metal cans, clean glass. No wet food, greasy/soiled paper, or sanitary items.\n"
        "- Sanitary waste: diapers, sanitary pads, bandages, used cotton/wipes — must be securely wrapped in paper/pouch, never mixed loosely with wet or dry waste.\n"
        "- Hazardous / E-waste: batteries, expired medicines, bulbs, electronics, sharps/broken glass — must be kept separate.\n\n"
        "CRITICAL RULES:\n"
        "1. Identify ONLY waste items that are CLEARLY VISIBLE in the photograph.\n"
        "2. DO NOT infer, guess, or assume contents inside closed, tied, opaque bags or occluded containers.\n"
        "3. If the image is blurry, too dark, out of focus, shows only a closed/opaque bag, contains no visible waste, "
        "or does not provide enough visual evidence to verify segregation, you MUST return status=\"uncertain\".\n"
        "4. Return status=\"confirmed\" ONLY when a clear segregation violation is directly visible "
        "(e.g., mixed wet & dry waste, wrong category vs booked waste type, contaminated recyclables, unwrapped sanitary waste, or hazardous/e-waste mixed in).\n"
        "5. Return status=\"not_detected\" ONLY when waste is clearly visible and appears properly segregated for the booked category with no visible violation.\n\n"
        "Respond ONLY with a valid JSON object matching this exact schema (no markdown fences, no extra text):\n"
        "{\n"
        '  "status": "confirmed | not_detected | uncertain",\n'
        '  "visible_items": ["item 1", "item 2"],\n'
        '  "anomaly_description": "concise description of the visible violation, or None if not_detected / insufficient clarity if uncertain",\n'
        '  "violation_category": "mixed_waste | wrong_bin_category | contaminated_recyclables | unwrapped_sanitary_waste | hazardous_or_ewaste | none | uncertain",\n'
        '  "confidence_score": 0.0,\n'
        '  "explanation": "1-2 concise sentences strictly describing only what is visibly observed"\n'
        "}"
    )


def _extract_json(raw_text: str) -> Dict[str, Any]:
    if not raw_text or not isinstance(raw_text, str):
        raise ValueError("Empty response from Gemini Vision model.")

    cleaned = raw_text.strip()
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, re.DOTALL)
    if fenced:
        parsed = json.loads(fenced.group(1))
        if isinstance(parsed, dict):
            return parsed

    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end != -1 and end > start:
        parsed = json.loads(cleaned[start : end + 1])
        if isinstance(parsed, dict):
            return parsed

    raise ValueError("Could not parse valid JSON object from Gemini Vision response.")


def validate_inspection_response(raw_data: Any) -> Dict[str, Any]:
    """
    Validate and normalize Gemini Vision structured JSON output.
    Raises ValueError if required fields are missing or invalid.
    """
    if not isinstance(raw_data, dict):
        raise ValueError("Model response must be a JSON object.")

    status = str(raw_data.get("status", "")).strip().lower()
    if status not in VALID_STATUSES:
        raise ValueError(f"Invalid status '{status}'. Expected one of {sorted(VALID_STATUSES)}.")

    raw_conf = raw_data.get("confidence_score")
    if isinstance(raw_conf, bool) or raw_conf is None:
        raise ValueError("Missing or invalid confidence_score.")
    try:
        confidence = float(raw_conf)
    except (TypeError, ValueError) as exc:
        raise ValueError("confidence_score must be a number.") from exc
    if confidence > 1.0 and confidence <= 100.0:
        confidence = confidence / 100.0
    if not (0.0 <= confidence <= 1.0):
        raise ValueError(f"confidence_score {confidence} out of range [0.0, 1.0].")
    confidence = round(confidence, 3)

    explanation = str(raw_data.get("explanation", "")).strip()
    if len(explanation) < 8:
        raise ValueError("explanation must be a non-empty descriptive string.")

    anomaly_description = str(raw_data.get("anomaly_description", "")).strip()
    violation_category = str(raw_data.get("violation_category", "")).strip().lower()
    if violation_category not in VALID_VIOLATION_CATEGORIES:
        violation_category = "none" if status == "not_detected" else ("uncertain" if status == "uncertain" else "mixed_waste")

    raw_items = raw_data.get("visible_items", [])
    if not isinstance(raw_items, list):
        raw_items = []
    visible_items: List[str] = [str(item).strip() for item in raw_items if str(item).strip()][:15]

    # Safety consistency rules
    if status == "confirmed" and confidence < 0.4:
        status = "uncertain"
        violation_category = "uncertain"
    elif status == "not_detected":
        violation_category = "none"
        if not anomaly_description:
            anomaly_description = "None"
    elif status == "uncertain":
        violation_category = "uncertain"
        if not anomaly_description:
            anomaly_description = "Image is unclear or insufficient to verify waste segregation."

    if not anomaly_description:
        anomaly_description = "Visible segregation violation detected." if status == "confirmed" else "None"

    return {
        "status": status,
        "visible_items": visible_items,
        "anomaly_description": anomaly_description,
        "violation_category": violation_category,
        "confidence_score": confidence,
        "explanation": explanation,
    }


def _make_uncertain_fallback(reason: str, error_code: str, model_used: str = "fallback") -> Dict[str, Any]:
    return {
        "status": "uncertain",
        "visible_items": [],
        "anomaly_description": "Unable to verify waste segregation automatically.",
        "violation_category": "uncertain",
        "confidence_score": 0.0,
        "explanation": reason,
        "model": model_used,
        "source": "fallback",
        "error_code": error_code,
    }


def _call_gemini_vision_api(
    api_key: str,
    model: str,
    image_bytes: bytes,
    mime_type: str,
    prompt: str,
) -> Tuple[str, str]:
    """
    Call Google Gemini Vision using the official `google-genai` SDK.
    Uses a crisp timeout and disables slow multi-retry 503 backoff per model so
    failover to a healthy compatible Gemini Flash model happens in <1 second.
    Returns (response_text, model_used).
    """
    from google import genai
    from google.genai import types

    http_opts_kwargs: Dict[str, Any] = {"timeout": 25_000}
    if hasattr(types, "HttpRetryOptions"):
        http_opts_kwargs["retry_options"] = types.HttpRetryOptions(attempts=1)
    client = genai.Client(api_key=api_key, http_options=types.HttpOptions(**http_opts_kwargs))
    image_part = types.Part.from_bytes(data=image_bytes, mime_type=mime_type)

    all_candidates: List[str] = [model]
    for fb in FALLBACK_FLASH_MODELS:
        if fb not in all_candidates:
            all_candidates.append(fb)

    # Try models not currently in 503/404 cooldown first, keeping cooled-down ones as last resort
    now_ts = time.monotonic()
    fresh = [m for m in all_candidates if _MODEL_COOLDOWN_UNTIL.get(m, 0.0) <= now_ts]
    cooled = [m for m in all_candidates if _MODEL_COOLDOWN_UNTIL.get(m, 0.0) > now_ts]
    candidate_models = fresh + cooled

    last_err: Optional[Exception] = None
    for idx, candidate in enumerate(candidate_models):
        try:
            response = client.models.generate_content(
                model=candidate,
                contents=[prompt, image_part],
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    temperature=0.1,
                    max_output_tokens=1024,
                ),
            )
            text = getattr(response, "text", None) or ""
            _MODEL_COOLDOWN_UNTIL.pop(candidate, None)
            return text, candidate
        except Exception as exc:
            last_err = exc
            err_lower = str(exc).lower()
            is_retryable_model_err = (
                "404" in err_lower
                or "not found" in err_lower
                or "is not supported" in err_lower
                or "invalid model" in err_lower
                or "503" in err_lower
                or "504" in err_lower
                or "500" in err_lower
                or "deadline" in err_lower
                or "unavailable" in err_lower
                or "high demand" in err_lower
                or "overloaded" in err_lower
                or "timed out" in err_lower
                or "timeout" in err_lower
            )
            if is_retryable_model_err and idx < len(candidate_models) - 1:
                _MODEL_COOLDOWN_UNTIL[candidate] = time.monotonic() + _MODEL_COOLDOWN_SECONDS
                logger.warning("Gemini model '%s' unavailable (%s); trying compatible Flash model.", candidate, type(exc).__name__)
                continue
            raise

    assert last_err is not None
    raise last_err


def inspect_waste_image(
    image_bytes: bytes,
    expected_waste_type: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Inspect a waste photograph with Google Gemini Vision.

    Returns structured JSON dict:
    {
        "status": "confirmed" | "not_detected" | "uncertain",
        "visible_items": [...],
        "anomaly_description": str,
        "violation_category": str,
        "confidence_score": float (0.0-1.0),
        "explanation": str,
        "model": str,
        "source": "gemini" | "fallback",
        "error_code": Optional[str],
        "image_meta": dict,
    }
    """
    try:
        processed_bytes, mime_type, image_meta = preprocess_and_validate_image(image_bytes)
    except ValueError as exc:
        res = _make_uncertain_fallback(str(exc), error_code="invalid_image")
        res["image_meta"] = {}
        return res

    # Reject completely blank / uniform frames immediately as uncertain (do not waste API quota)
    if image_meta.get("luma_stddev", 0.0) < 3.0:
        res = _make_uncertain_fallback(
            "Image appears blank, extremely dark, or uniformly blurred with no visible waste items.",
            error_code="insufficient_image_quality",
        )
        res["image_meta"] = image_meta
        return res

    api_key, model = _get_gemini_config()
    if not api_key:
        logger.warning("GEMINI_API_KEY is not configured; returning uncertain fallback.")
        res = _make_uncertain_fallback(
            "AI inspection service is not configured. Please perform manual doorstep verification.",
            error_code="missing_api_key",
        )
        res["image_meta"] = image_meta
        return res

    prompt = _build_inspection_prompt(expected_waste_type=expected_waste_type)

    try:
        raw_text, model_used = _call_gemini_vision_api(
            api_key=api_key,
            model=model,
            image_bytes=processed_bytes,
            mime_type=mime_type,
            prompt=prompt,
        )
        parsed = _extract_json(raw_text)
        validated = validate_inspection_response(parsed)
        validated["model"] = model_used
        validated["source"] = "gemini"
        validated["error_code"] = None
        validated["image_meta"] = image_meta
        return validated
    except Exception as exc:
        err_str = str(exc)
        err_lower = err_str.lower()
        if "429" in err_lower or "resource_exhausted" in err_lower or "rate" in err_lower or "quota" in err_lower:
            logger.warning("Gemini Vision rate limit/quota hit: %s", type(exc).__name__)
            res = _make_uncertain_fallback(
                "AI inspection is temporarily rate-limited. Please retry in a moment or verify manually.",
                error_code="rate_limited",
                model_used=model,
            )
        elif isinstance(exc, (ValueError, json.JSONDecodeError)):
            logger.warning("Gemini Vision returned invalid structured response: %s", exc)
            res = _make_uncertain_fallback(
                "AI inspection could not produce a verified assessment for this image. Please retake a clearer photo or verify manually.",
                error_code="invalid_model_response",
                model_used=model,
            )
        else:
            logger.warning("Gemini Vision API error (%s): %s", type(exc).__name__, exc)
            res = _make_uncertain_fallback(
                "AI inspection service is temporarily unavailable. Please perform manual doorstep verification.",
                error_code="api_error",
                model_used=model,
            )
        res["image_meta"] = image_meta
        return res
