"""Pipecat LiveKit pipeline — NOT IMPLEMENTED until LiveKit + GPU models are installed."""

STATUS = "NOT IMPLEMENTED"


def build_pipeline():
    raise RuntimeError(
        "Pipecat+LiveKit SIP pipeline is not running on this host. "
        "Use voice-agent WebSocket /ws/call, or install LiveKit with a TEST SIP number (never 1930)."
    )
