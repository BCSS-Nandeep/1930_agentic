# Testing

```powershell
cd backend
$env:PYTHONPATH = (Get-Location).Path
..\ .venv\Scripts\python.exe -m pytest -q
```

Covers language ID, UPI classification, amount extraction, OTP masking, prompt injection, priority, workflow, login, case isolation refusal.

## Manual demo

1. Start API, voice-agent, frontend.
2. `/call` → Start call → type: `Na account nunchi 50,000 UPI transfer ayyindi.`
3. Answer questions (time, bank, how, UTR unknown, name, no suspect, yes).
4. Note `CYB-POC-2026-00000N`.
5. Login officer → dashboard shows case without SQL.
6. Change status/priority → events + audit.

Voice scripts in the product spec (English, Telugu, Hindi, OTP, angry caller) can be typed if STT is noisy.
