"""Functional check: Ollama LLM + SQLite grievance API. LiveKit is reported, not required."""

from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request
import uuid

API = "http://127.0.0.1:8000"
SVC = {"X-Service-Token": "change-me-service-token", "Content-Type": "application/json"}


def get(path: str, headers: dict | None = None, timeout: int = 90):
    req = urllib.request.Request(API + path, headers=headers or {})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def post(path: str, body: dict, headers: dict | None = None, timeout: int = 120):
    h = dict(headers or SVC)
    req = urllib.request.Request(API + path, data=json.dumps(body).encode(), headers=h, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def answer(question: str) -> str:
    q = question.lower()
    if "confirm" in q or "read back" in q or "here is what i have recorded" in q:
        return "yes confirm"
    if "when" in q or "date" in q or "time" in q:
        return "today morning"
    if "bank" in q or "upi app" in q:
        return "SBI PhonePe"
    if "utr" in q or "transaction id" in q:
        return "I do not know the UTR"
    if "name" in q:
        return "Ravi Kumar"
    if "suspect" in q:
        return "I do not have suspect details"
    return "Na account nunchi 50,000 UPI transfer ayyindi."


def main() -> int:
    report: dict = {"steps": []}
    try:
        health = get("/health")
        report["steps"].append({"step": "health", "ok": health.get("status") == "ok", "data": health})
    except Exception as exc:
        print(json.dumps({"ok": False, "error": f"API not running: {exc}"}))
        return 1

    try:
        status = get("/api/integrations/status", SVC)
        report["steps"].append({"step": "integrations", "ok": True, "data": status})
    except urllib.error.HTTPError as exc:
        report["steps"].append({"step": "integrations", "ok": False, "error": exc.read().decode()})
        status = {}

    llm_ok = bool((status.get("llm") or {}).get("ok"))
    livekit_ok = bool((status.get("livekit") or {}).get("ok"))
    db_ok = bool((status.get("database") or {}).get("ok"))

    cid = "fn-" + uuid.uuid4().hex[:8]
    post("/api/internal/calls", {"call_id": cid, "caller_phone": "9999999999"})
    state = None
    text = ""
    created = None
    transcript = []
    for _ in range(12):
        out = post(
            "/api/internal/agent/turn",
            {"call_id": cid, "text": text, "state": state, "caller_phone": "9999999999"},
        )
        state = out["state"]
        reply = out["reply"]
        transcript.append({"agent": reply[:240], "case": out.get("case")})
        if out.get("case"):
            created = out["case"]
            break
        if state.get("done") or state.get("aborted"):
            break
        text = answer(reply)

    login = post("/api/auth/login", {"username": "officer", "password": "ChangeMe!Officer123"}, {"Content-Type": "application/json"})
    token = login["access_token"]
    cases = get("/api/cases", {"Authorization": "Bearer " + token})
    case_ok = bool(created and any(c.get("case_number") == created.get("case_number") for c in cases))

    report["result"] = {
        "api": True,
        "sqlite": db_ok,
        "ollama_llm": llm_ok,
        "livekit_localhost": livekit_ok,
        "grievance_case_created": case_ok,
        "case": created,
        "livekit_note": "LiveKit process is not running on :7880. API/LLM tests do not need it. Start `livekit-server --dev` when you want WebRTC/SIP.",
    }
    report["transcript"] = transcript
    print(json.dumps(report, indent=2, ensure_ascii=True))
    if not (db_ok and case_ok):
        return 2
    if not llm_ok:
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
