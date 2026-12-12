"""Exercise only the local demo API. No external requests or user photos."""

from pathlib import Path
import time
import uuid

import httpx

with httpx.Client(base_url="http://127.0.0.1:8765/v1/", trust_env=False, timeout=30) as client:
    status = client.get("status").raise_for_status().json()
    if not status["preview"] or status["mode"] != "demo":
        raise SystemExit("Refusing to run outside local preview")
    session = client.post("sessions", json={"preview": True}).raise_for_status().json()
    client.headers["Authorization"] = "Token " + session["token"]
    try:
        sample = Path(__file__).resolve().parents[1] / "samples/0.png"
        with sample.open("rb") as source:
            style = (
                client.post("analyses", data={"consent": "v1-demo"}, files={"photo": source})
                .raise_for_status()
                .json()
            )
        print("Parsed demo fields", sorted(style))
        body = {
            "key": str(uuid.uuid4()),
            "profiles": [],
            "crop": "half",
            "style": style,
            "edit": "",
            "consent": "v1-demo",
        }
        for _ in range(2):
            client.post("generations", json=body).raise_for_status()
        for _ in range(45):
            shoots = client.get("generations").raise_for_status().json()
            if len(shoots) == 1 and [f["state"] for f in shoots[0]["frames"]] == ["done", "done"]:
                break
            time.sleep(1)
        else:
            raise RuntimeError("Worker did not finish")
        assert client.get("me").json()["credits"] == 8
        for frame in shoots[0]["frames"]:
            url = "works/" + frame["id"]
            image = client.get(url).raise_for_status()
            assert image.content.startswith(b"\x89PNG")
            client.patch(url, json={"feedback": "愿意保存"}).raise_for_status()
            client.delete(url).raise_for_status()
            assert client.get(url).status_code == 404
        print("Two works returned, credited once, feedback and deletion OK")
    finally:
        client.delete("me", headers={"X-Confirm": "delete"}).raise_for_status()
