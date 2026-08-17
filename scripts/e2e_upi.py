import json
import uuid
import urllib.request

base = "http://127.0.0.1:8000"
h = {"X-Service-Token": "change-me-service-token", "Content-Type": "application/json"}
cid = "e2e-" + uuid.uuid4().hex[:8]


def post(path, body):
    req = urllib.request.Request(base + path, data=json.dumps(body).encode(), headers=h, method="POST")
    with urllib.request.urlopen(req) as r:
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
    if "how the fraud" in q or "how can i help" in q or "describe" in q:
        return "Na account nunchi 50,000 UPI transfer ayyindi."
    if "name" in q:
        return "Ravi Kumar"
    if "suspect" in q:
        return "I do not have suspect details"
    if "confirm" in q or "read back" in q or "recorded" in q:
        return "yes confirm"
    return "Na account nunchi 50,000 UPI transfer ayyindi."


post("/api/internal/calls", {"call_id": cid, "caller_phone": "9999999999"})
state = None
text = ""
for _ in range(12):
    out = post("/api/internal/agent/turn", {"call_id": cid, "text": text, "state": state, "caller_phone": "9999999999"})
    state = out["state"]
    reply = out["reply"]
    print("AGENT:", reply.encode("ascii", "replace").decode()[:350])
    print("CASE:", out.get("case"))
    if state.get("done"):
        break
    text = answer(reply)

req = urllib.request.Request(
    base + "/api/auth/login",
    data=json.dumps({"username": "officer", "password": "ChangeMe!Officer123"}).encode(),
    headers={"Content-Type": "application/json"},
)
tok = json.loads(urllib.request.urlopen(req).read())["access_token"]
oh = {"Authorization": "Bearer " + tok}
cases = json.loads(urllib.request.urlopen(urllib.request.Request(base + "/api/cases", headers=oh)).read())
print("CASES", json.dumps(cases)[:2000])
