"""LangGraph orchestration for 1930 voice grievance turns.

Per-utterance invoke; ConversationState in SESSIONS is the durable checkpoint.
Falls back to linear node sequencing if langgraph is unavailable or disabled.
"""

from __future__ import annotations

from typing import Any, TypedDict

from app.agent.graph_nodes import (
    TurnPayload,
    node_amount_confirm,
    node_call_tool,
    node_check,
    node_confirm_speak,
    node_control,
    node_file,
    node_plan_speak,
    node_receive,
    node_recover,
    node_understand,
    run_nodes_linear,
)
from app.config import get_settings
from app.conversation.session import ConversationState
from app.monitoring.logging import log_event

_HAS_LANGGRAPH = False
try:
    from langgraph.graph import END, StateGraph

    _HAS_LANGGRAPH = True
except ImportError:  # pragma: no cover
    StateGraph = None  # type: ignore[misc, assignment]
    END = None  # type: ignore[misc, assignment]


class GraphState(TypedDict, total=False):
    payload: TurnPayload


_compiled = None


def langgraph_available() -> bool:
    return _HAS_LANGGRAPH


def _wrap(fn):
    async def _node(gs: GraphState) -> GraphState:
        from app.monitoring.trace import bind_trace, current_trace

        payload = gs["payload"]
        # LangGraph may run each node in a fresh ContextVar scope — rebind turn trace.
        token = None
        if getattr(payload, "trace", None) is not None:
            token = bind_trace(payload.trace)
        elif current_trace() is not None:
            payload.trace = current_trace()
        try:
            updated = await fn(payload)
            if getattr(updated, "trace", None) is None and current_trace() is not None:
                updated.trace = current_trace()
            return {"payload": updated}
        finally:
            if token is not None:
                from app.monitoring.trace import _current

                _current.reset(token)

    return _node


def _after_receive(gs: GraphState) -> str:
    p = gs["payload"]
    if p.halt:
        return "end"
    return "control"


def _after_control(gs: GraphState) -> str:
    p = gs["payload"]
    if p.halt:
        return "end"
    if p.route == "file":
        return "file"
    return "understand"


def _after_understand(gs: GraphState) -> str:
    if gs["payload"].route == "recover":
        return "recover"
    return "check"


def _after_recover(gs: GraphState) -> str:
    p = gs["payload"]
    if p.halt:
        return "end"
    return "understand"


def _after_check(gs: GraphState) -> str:
    return gs["payload"].route


def _after_call_tool(gs: GraphState) -> str:
    p = gs["payload"]
    if p.halt:
        return "end"
    if p.route == "plan_speak":
        return "plan_speak"
    return "end"


def get_compiled_graph():
    """Compile once. Nodes reuse existing Hybrid B helpers."""
    global _compiled
    if _compiled is not None:
        return _compiled
    if not _HAS_LANGGRAPH:
        raise ImportError("langgraph not installed")

    g = StateGraph(GraphState)
    g.add_node("receive", _wrap(node_receive))
    g.add_node("control", _wrap(node_control))
    g.add_node("understand", _wrap(node_understand))
    g.add_node("recover", _wrap(node_recover))
    g.add_node("check", _wrap(node_check))
    g.add_node("amount_confirm", _wrap(node_amount_confirm))
    g.add_node("call_tool", _wrap(node_call_tool))
    g.add_node("confirm_speak", _wrap(node_confirm_speak))
    g.add_node("plan_speak", _wrap(node_plan_speak))
    g.add_node("file", _wrap(node_file))

    g.set_entry_point("receive")
    g.add_conditional_edges(
        "receive",
        _after_receive,
        {"end": END, "control": "control"},
    )
    g.add_conditional_edges(
        "control",
        _after_control,
        {"end": END, "file": "file", "understand": "understand"},
    )
    g.add_conditional_edges(
        "understand",
        _after_understand,
        {"recover": "recover", "check": "check"},
    )
    g.add_conditional_edges(
        "recover",
        _after_recover,
        {"end": END, "understand": "understand"},
    )
    g.add_conditional_edges(
        "check",
        _after_check,
        {
            "amount_confirm": "amount_confirm",
            "call_tool": "call_tool",
            "confirm_speak": "confirm_speak",
            "plan_speak": "plan_speak",
            "file": "file",
        },
    )
    g.add_conditional_edges(
        "call_tool",
        _after_call_tool,
        {"end": END, "plan_speak": "plan_speak"},
    )
    g.add_edge("amount_confirm", END)
    g.add_edge("confirm_speak", END)
    g.add_edge("plan_speak", END)
    g.add_edge("file", END)

    _compiled = g.compile()
    log_event("LANGGRAPH", "compiled", nodes=list(g.nodes.keys()) if hasattr(g, "nodes") else [])
    return _compiled


async def run_grievance_turn(agent: Any, state: ConversationState, user_text: str) -> Any:
    """Public entry used by GrievanceAgent.turn."""
    settings = get_settings()
    payload = TurnPayload(agent=agent, state=state, user_text=user_text or "")

    use_graph = bool(getattr(settings, "langgraph_enabled", True)) and _HAS_LANGGRAPH
    if use_graph:
        try:
            graph = get_compiled_graph()
            out = await graph.ainvoke({"payload": payload})
            result = out["payload"].result
            if result is None:
                log_event("LANGGRAPH", "empty_result_fallback", session_id=str(state.call_id))
                return await run_nodes_linear(TurnPayload(agent=agent, state=state, user_text=user_text or ""))
            if isinstance(result.debug, dict):
                result.debug["orchestrator"] = "langgraph"
            return result
        except Exception as exc:
            log_event(
                "LANGGRAPH",
                "invoke_failed_linear_fallback",
                session_id=str(state.call_id),
                error=str(exc)[:200],
            )
            # Do not re-run if state already mutated mid-graph — only fall back when
            # compilation/invoke failed before receive. If messages grew, still try linear
            # only when no result was produced; linear on already-mutated state is unsafe.
            # Safest: if halt/result missing and turn just started, linear; else raise soft reply.
            if not state.messages or (state.greeted and state.turn_index == 0 and not payload.halt):
                return await run_nodes_linear(TurnPayload(agent=agent, state=state, user_text=user_text or ""))
            from app.agent.agent import _emit

            reply = (
                "Maaf kijiye, system mein temporary problem aa gayi. Kripya dobara boliye."
                if not state.language.startswith("en")
                else "Sorry, a temporary system issue occurred. Please say that again."
            )
            return _emit(state, reply, debug={"node": "graph_error", "error": str(exc)[:160]})

    result = await run_nodes_linear(payload)
    if result and isinstance(result.debug, dict):
        result.debug["orchestrator"] = "linear"
    return result


def reset_compiled_graph_for_tests() -> None:
    global _compiled
    _compiled = None
