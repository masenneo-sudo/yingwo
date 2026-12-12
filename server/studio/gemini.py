"""Google Gemini REST adapter. No image URLs, tools, provider fallback or automatic retries."""

import base64
import io
import json

import httpx
from cryptography.fernet import Fernet
from django.conf import settings
from django.utils.crypto import salted_hmac
from PIL import Image

ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/"
ANALYZER = "gemini-3.6-flash"
MODELS = {
    "gemini-nano-banana-3": "Nano Banana 3",
    "gemini-nano-banana-2.1": "Nano Banana 2.1",
    "gemini-3-pro-image": "Nano Banana Pro",
    "gemini-3.1-flash-image": "Nano Banana 2",
}
ROLES = ("face", "body", "left", "right", "side")


def cipher():
    secret = salted_hmac("studio.gemini.v1", "api-key", algorithm="sha256").digest()
    return Fernet(base64.urlsafe_b64encode(secret))


def key_for(pipeline):
    if pipeline.google_secret:
        return cipher().decrypt(pipeline.google_secret.encode()).decode()
    return settings.GEMINI_API_KEY


def request(model, key, body=None):
    if model not in (*MODELS, ANALYZER) or not key:
        raise ValueError("Google configuration unavailable")
    headers = {"x-goog-api-key": key}
    if body is None:
        response = httpx.get(ENDPOINT + model, headers=headers, timeout=8)
    else:
        response = httpx.post(
            ENDPOINT + model + ":generateContent", headers=headers, json=body, timeout=180
        )
    response.raise_for_status()
    return response.json()


def check_models(model, key):
    for name in (model, ANALYZER):
        item = request(name, key)
        if "generateContent" not in item.get("supportedGenerationMethods", []):
            raise ValueError("Model unavailable")


def inline(data):
    return {"inlineData": {"mimeType": "image/jpeg", "data": base64.b64encode(data).decode()}}


class GoogleBlocked(Exception):
    pass


def parts(result):
    candidates = result.get("candidates", [])
    if not candidates or candidates[0].get("finishReason") != "STOP":
        raise GoogleBlocked()
    return [p for p in candidates[0]["content"]["parts"] if not p.get("thought")]


def analyze(key, data, instruction, schema):
    return parse_analysis(request(ANALYZER, key, analysis_body(data, instruction, schema)), schema)


def analysis_body(data, instruction, schema):
    return {
        "contents": [{"role": "user", "parts": [{"text": instruction}, inline(data)]}],
        "generationConfig": {
            "responseMimeType": "application/json",
            "responseJsonSchema": schema,
        },
    }


def parse_analysis(result, schema):
    return style_values("".join(p.get("text", "") for p in parts(result)), schema)


def style_values(raw, schema):
    values = json.loads(raw)
    if not isinstance(values, dict) or not all(
        isinstance(values.get(k), str) for k in schema["required"]
    ):
        raise ValueError("Invalid analysis")
    return {field: values[field][:180] for field in schema["required"]}


def generate(model, key, portraits, prompt):
    if model not in MODELS:
        raise ValueError("Invalid generator")
    return parse_image(request(model, key, image_body(portraits, prompt)))


def image_body(portraits, prompt):
    by_role = {p.role: p for p in portraits}
    inputs = [{"text": prompt}]
    for role in [r for r in ROLES if r in by_role][:4]:
        with by_role[role].photo.open("rb") as src:
            inputs.extend([{"text": "Same person, reference: " + role}, inline(src.read())])
    return {
        "contents": [{"role": "user", "parts": inputs}],
        "generationConfig": {
            "responseModalities": ["IMAGE"],
            "imageConfig": {"aspectRatio": "3:4", "imageSize": "1K"},
        },
    }


def parse_image(result):
    for part in parts(result):
        image = part.get("inlineData", {})
        if image.get("mimeType") not in ("image/png", "image/jpeg", "image/webp"):
            continue
        raw = base64.b64decode(image["data"], validate=True)
        return normalize_image(raw), result.get("usageMetadata") or {}
    raise ValueError("No image")


def normalize_image(raw):
    with Image.open(io.BytesIO(raw), formats=["PNG", "JPEG", "WEBP"]) as src:
        if src.width * src.height > 6_000_000:
            raise ValueError("Unexpected image size")
        rgb = src.convert("RGB")
        rgb.info.clear()
        output = io.BytesIO()
        rgb.save(output, format="PNG")
    return output.getvalue()
