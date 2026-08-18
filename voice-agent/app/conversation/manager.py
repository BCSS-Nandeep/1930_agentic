from app.conversation.session import ConversationState, SESSIONS


class ConversationManager:
    def create(self, **kwargs) -> ConversationState:
        return SESSIONS.create(**kwargs)

    def get(self, call_id: str) -> ConversationState | None:
        return SESSIONS.get(call_id)

    def end(self, call_id: str, reason: str = "hangup") -> None:
        st = SESSIONS.get(call_id)
        if st:
            st.disconnect_reason = reason
        SESSIONS.drop(call_id)
