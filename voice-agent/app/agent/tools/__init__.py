"""Allowlisted read-only tools for the voice agent. No dynamic execution."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from app.agent.state import ConversationPhase


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]
    allowed_phases: frozenset[ConversationPhase]
    timeout_seconds: float = 5.0
    read_only: bool = True
    permission: str = "case_read"


Handler = Callable[[dict[str, Any], Any], Awaitable[dict[str, Any]] | dict[str, Any]]


@dataclass
class ToolRegistry:
    _tools: dict[str, ToolSpec] = field(default_factory=dict)
    _handlers: dict[str, Handler] = field(default_factory=dict)

    def register(self, spec: ToolSpec, handler: Handler) -> None:
        if not spec.name or not spec.name.replace("_", "").isalnum():
            raise ValueError(f"invalid tool name: {spec.name!r}")
        self._tools[spec.name] = spec
        self._handlers[spec.name] = handler

    def get(self, name: str) -> ToolSpec | None:
        return self._tools.get(name)

    def handler(self, name: str) -> Handler | None:
        return self._handlers.get(name)

    def list_tools(self) -> list[str]:
        return sorted(self._tools)


REGISTRY = ToolRegistry()

__all__ = ["REGISTRY", "ToolSpec", "ToolRegistry", "Handler"]
