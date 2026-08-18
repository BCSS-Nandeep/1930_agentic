"""Conversation history helpers."""

from app.conversation.session import ConversationState


def append_turn(state: ConversationState, role: str, content: str) -> None:
    state.messages.append({"role": role, "content": content})
