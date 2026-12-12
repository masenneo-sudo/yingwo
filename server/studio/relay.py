"""Explicit, operator-managed third-party image endpoints."""

import base64
import ipaddress
import json
import re
import socket
from urllib.parse import urlsplit

import httpx
from cryptography.fernet import Fernet
from django.utils.crypto import salted_hmac

from . import gemini

MODEL = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.:+@-]*(?:/[A-Za-z0-9_][A-Za-z0-9_.:+@-]*)*")
MAX_JSON = 20_000_000


class RelayError(ValueError):
    pass


def endpoint(value, *, download=False):
    if not value.isascii() or not value.isprintable() or any(c in value for c in " \\#"):
        raise RelayError("请使用完整的 HTTPS 地址。")
    u = urlsplit(value)
    host = u.hostname or ""
    if (
        u.scheme != "https"
        or u.port not in (None, 443)
        or u.username is not None
        or not re.fullmatch(r"(?:[a-z0-9-]+\.)+[a-z0-9-]+", host)
        or host.endswith((".local", ".internal", ".localhost"))
    ):
        raise RelayError("仅支持公网 HTTPS 域名和 443 端口。")
    if not download and (
        "?" in value or ".." in u.path or not re.fullmatch(r"[/a-zA-Z0-9_.~:@+-]*", u.path)
    ):
        raise RelayError("Base URL 不能包含密钥、参数或相对路径。")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return host
    raise RelayError("请使用中转站域名。")


def normalize(value, protocol):
    clean = value.rstrip("/")
    endpoint(clean)
    tail = urlsplit(clean).path
    if tail.endswith(("/images/edits", "/images/generations", "/chat/completions", "/models")):
        raise RelayError("请填写 Base URL，移除末尾的具体接口路径。")
    if not tail:
        clean += "/v1beta" if protocol == "gemini" else "/v1"
    return clean


def pinned(host):
    # Resolve once. Send to this exact public IP with the original TLS SNI and Host.
    try:
        answers = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise RelayError("域名解析失败") from exc
    ips = [ipaddress.ip_address(x[4][0]) for x in answers]
    if not ips or any(
        not ip.is_global
        or ip.is_multicast
        or ip.is_reserved
        or (ip.version == 6 and (ip.ipv4_mapped or ip.sixtofour or ip.teredo))
        for ip in ips
    ):
        raise RelayError("仅允许公网地址")
    return str(min(ips, key=lambda ip: ip.version))


def fetch(
    url, *, method="GET", headers=None, limit=MAX_JSON, timeout=180, download=False, **kwargs
):
    host = endpoint(url, download=download)
    target = httpx.URL(url).copy_with(host=pinned(host))
    with (
        httpx.Client(trust_env=False, follow_redirects=False, timeout=timeout) as client,
        client.stream(
            method,
            target,
            headers={"Host": host, "Accept-Encoding": "identity", **(headers or {})},
            extensions={"sni_hostname": host},
            **kwargs,
        ) as response,
    ):
        response.raise_for_status()
        if response.headers.get("content-encoding", "identity").lower() != "identity":
            raise RelayError("Unexpected encoding")
        data = bytearray()
        for block in response.iter_bytes(65536):
            if len(data) + len(block) > limit:
                raise RelayError("Response too large")
            data.extend(block)
        return bytes(data)


def cipher(base_url):
    secret = salted_hmac("studio.relay.v1", base_url, algorithm="sha256").digest()
    return Fernet(base64.urlsafe_b64encode(secret))


def request(site, path, **kwargs):
    key = cipher(site.base_url).decrypt(site.secret.encode()).decode()
    headers = (
        {"x-goog-api-key": key}
        if site.protocol == "gemini" and not site.bearer
        else {"Authorization": "Bearer " + key}
    )
    result = json.loads(fetch(site.base_url + path, headers=headers, **kwargs))
    if not isinstance(result, dict) or result.get("error"):
        raise RelayError("Invalid response")
    return result


def check(site):
    result = request(site, "/models", limit=2_000_000, timeout=10)
    rows = result.get("data", result.get("models"))
    if not isinstance(rows, list):
        raise RelayError("Missing model list")
    ids = {
        str(row.get("id") or row.get("name", "")).removeprefix("models/")
        for row in rows
        if isinstance(row, dict)
    }
    return site.generator in ids


def gemini_path(model):
    if not MODEL.fullmatch(model):
        raise RelayError("Invalid model")
    return "/models/" + model + ":generateContent"


def analyze(site, data, instruction, schema):
    if not site.analyzer:
        raise RelayError("Analysis disabled")
    if site.protocol == "gemini":
        result = request(
            site,
            gemini_path(site.analyzer),
            method="POST",
            json=gemini.analysis_body(data, instruction, schema),
        )
        return gemini.parse_analysis(result, schema)
    prompt = (
        instruction
        + " 只返回 JSON 对象，字段依次为 outfit、pose、scene、lighting、framing，值均为字符串。"
    )
    content = [
        {"type": "text", "text": prompt},
        {
            "type": "image_url",
            "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(data).decode()},
        },
    ]
    result = request(
        site,
        "/chat/completions",
        method="POST",
        json={
            "model": site.analyzer,
            "messages": [{"role": "user", "content": content}],
            "stream": False,
        },
    )
    text = result["choices"][0]["message"]["content"].strip()
    return gemini.style_values(
        text.removeprefix("```json").removeprefix("```").removesuffix("```"), schema
    )


def usage_counts(data):
    # Never persist arbitrary returned metadata, prompts or signed URLs.
    names = (
        "prompt_tokens",
        "completion_tokens",
        "total_tokens",
        "promptTokenCount",
        "candidatesTokenCount",
        "totalTokenCount",
    )
    return {k: data[k] for k in names if isinstance(data, dict) and type(data.get(k)) is int}


def generate(site, portraits, prompt):
    if site.protocol == "gemini":
        result = request(
            site,
            gemini_path(site.generator),
            method="POST",
            json=gemini.image_body(portraits, prompt),
        )
        data, usage = gemini.parse_image(result)
        return data, usage_counts(usage)
    field = "image[]" if len(portraits) > 1 and not site.repeat_image else "image"
    files = []
    for portrait in sorted(portraits, key=lambda p: gemini.ROLES.index(p.role)):
        with portrait.photo.open("rb") as src:
            files.append((field, (portrait.role + ".jpg", src.read(), "image/jpeg")))
    fields = {"model": site.generator, "prompt": prompt, "n": "1"}
    if site.size:
        fields["size"] = site.size
    result = request(site, "/images/edits", method="POST", data=fields, files=files)
    item = result["data"][0]
    if item.get("b64_json"):
        raw = base64.b64decode(item["b64_json"], validate=True)
    elif isinstance(item.get("url"), str):
        raw = fetch(item["url"], limit=14_000_000, timeout=40, download=True)
    else:
        raise RelayError("No image")
    return gemini.normalize_image(raw), usage_counts(result.get("usage"))
