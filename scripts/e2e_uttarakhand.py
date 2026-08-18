"""HTTP-free multi-turn Hindi UPI story against the in-process agent."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "voice-agent"
sys.path.insert(0, str(ROOT))

from app.agent.agent import GrievanceAgent  # noqa: E402
from app.conversation.session import SESSIONS  # noqa: E402


async def main() -> None:
    agent = GrievanceAgent()
    s = SESSIONS.create(caller_phone="9999999999")
    utterances = [
        "",
        "Mere account se pachaas hazaar rupaye chale gaye.",
        "Aaj subah.",
        "UPI.",
        "SBI, Google Pay.",
        "UTR nahi pata.",
        "Ravi Kumar",
        "haan",
    ]
    for u in utterances:
        r = await agent.turn(s, u)
        print("USER:", u or "[start]")
        print("AGENT:", r.reply)
        print("DONE:", r.done, "FIELD:", r.next_field)
        print("---")
        if r.done:
            break
    print(json.dumps(s.grievance.dump_public(), ensure_ascii=False, indent=2))
    SESSIONS.drop(str(s.call_id))


if __name__ == "__main__":
    asyncio.run(main())
