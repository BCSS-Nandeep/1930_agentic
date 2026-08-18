"""Text-only grievance interviewer. No Twilio, no audio.

Usage (from voice-agent/):
    python -m app.dev_chat
"""

from __future__ import annotations

import asyncio
import json

from dotenv import load_dotenv
from pathlib import Path

load_dotenv(Path(__file__).resolve().parents[1].parent / ".env")

from app.agent.agent import agent
from app.conversation.session import SESSIONS
from app.monitoring.logging import setup_logging


async def _run() -> None:
    setup_logging()
    state = SESSIONS.create(caller_phone="dev-chat")
    print("=== Uttarakhand grievance agent (text) ===")
    print("Type Hindi/Hinglish. Empty line repeats listen prompt. 'quit' exits.\n")
    result = await agent.turn(state, "")
    print("Agent:", result.reply)
    while True:
        try:
            user = input("You: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if user.lower() in {"quit", "exit", "q"}:
            break
        result = await agent.turn(state, user)
        if state.last_debug:
            print(state.last_debug)
        else:
            print("Agent:", result.reply)
        if result.debug.get("patch"):
            print("  extracted:", json.dumps(result.debug["patch"], ensure_ascii=False))
        if result.done:
            print("\n--- Final grievance ---")
            print(json.dumps(state.grievance.dump_public(), ensure_ascii=False, indent=2))
            break
    SESSIONS.drop(str(state.call_id))


def main() -> None:
    asyncio.run(_run())


if __name__ == "__main__":
    main()
