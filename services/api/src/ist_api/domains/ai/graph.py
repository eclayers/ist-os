"""LangGraph 1.2.25 HITL StateGraph enforcing interrupt() before any DB write."""

from __future__ import annotations

from typing import Any, TypedDict

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from sqlalchemy.ext.asyncio import AsyncSession

from ist_api.core.security import AuthPrincipal
from ist_api.domains.ai.circuit_breaker import AICircuitBreaker, AICircuitOpenError
from ist_api.domains.ai.model_armor import ModelArmorGuard
from ist_api.domains.ai.provider import (
    CopilotIntentPlan,
    GeminiProvider,
    is_capability_help_query,
)
from ist_api.domains.ai.rag import hybrid_policy_rag_search
from ist_api.domains.ai.tools import (
    WRITE_INTENT_ACTION_MAP,
    assert_tool_rbac,
    prepare_write_proposal,
    run_capabilities_help_tool,
    run_find_free_venues_tool,
    run_safe_bunk_tool,
)


class CopilotGraphState(TypedDict, total=False):
    redacted_query: str
    caller_names: tuple[str, ...]
    intent: str
    plan: dict[str, Any]
    model_used: str
    input_tokens: int
    output_tokens: int
    fallback_mode: bool
    read_result: dict[str, Any]
    proposal_draft: dict[str, Any]
    approval: dict[str, Any]


async def _classify_node(state: CopilotGraphState, config: RunnableConfig) -> CopilotGraphState:
    cfg = config["configurable"]
    provider: GeminiProvider = cfg["provider"]
    breaker: AICircuitBreaker = cfg["breaker"]
    redacted_query = state["redacted_query"]

    if is_capability_help_query(redacted_query):
        return {
            "intent": "COPILOT_CAPABILITIES",
            "plan": {"intent": "COPILOT_CAPABILITIES"},
            "model_used": "copilot-capabilities",
            "input_tokens": 0,
            "output_tokens": 0,
            "fallback_mode": False,
        }

    if breaker.is_open():
        return {
            "intent": "POLICY_RAG_QA",
            "plan": {"intent": "POLICY_RAG_QA", "rag_query": redacted_query},
            "model_used": "pg_trgm-fallback",
            "input_tokens": 0,
            "output_tokens": 0,
            "fallback_mode": True,
        }

    try:
        gen = await breaker.execute(lambda: provider.classify_intent(redacted_query))
        return {
            "intent": gen.value.intent,
            "plan": gen.value.model_dump(mode="json"),
            "model_used": gen.model_used,
            "input_tokens": gen.usage.input_tokens,
            "output_tokens": gen.usage.output_tokens,
            "fallback_mode": False,
        }
    except AICircuitOpenError:
        return {
            "intent": "POLICY_RAG_QA",
            "plan": {"intent": "POLICY_RAG_QA", "rag_query": redacted_query},
            "model_used": "pg_trgm-fallback",
            "input_tokens": 0,
            "output_tokens": 0,
            "fallback_mode": True,
        }


def _route_after_classify(state: CopilotGraphState) -> str:
    intent = state.get("intent", "POLICY_RAG_QA")
    if intent in WRITE_INTENT_ACTION_MAP:
        return "write_hitl"
    return "read_only"


async def _read_only_node(state: CopilotGraphState, config: RunnableConfig) -> CopilotGraphState:
    cfg = config["configurable"]
    principal: AuthPrincipal = cfg["principal"]
    session: AsyncSession = cfg["session"]
    provider: GeminiProvider = cfg["provider"]
    guard: ModelArmorGuard = cfg["guard"]
    breaker: AICircuitBreaker = cfg["breaker"]

    plan = CopilotIntentPlan.model_validate(state["plan"])
    assert_tool_rbac(principal, plan.intent)

    if plan.intent == "COPILOT_CAPABILITIES":
        res = run_capabilities_help_tool(principal=principal)
        return {
            "read_result": {
                "intent": plan.intent,
                "title": res["title"],
                "answer_md": res["answer_md"],
                "citations": [],
                "telemetry": res["telemetry"],
                "fallback_mode": bool(state.get("fallback_mode", False)),
                "grounded": True,
            }
        }

    if plan.intent == "SAFE_BUNK_TELEMETRY":
        res = await run_safe_bunk_tool(principal=principal, session=session)
        return {
            "read_result": {
                "intent": plan.intent,
                "title": res["title"],
                "answer_md": res["answer_md"],
                "citations": [],
                "telemetry": res["telemetry"],
                "fallback_mode": bool(state.get("fallback_mode", False)),
                "grounded": True,
            }
        }

    if plan.intent == "FIND_FREE_VENUES":
        res = await run_find_free_venues_tool(session=session, min_capacity=plan.min_capacity)
        return {
            "read_result": {
                "intent": plan.intent,
                "title": res["title"],
                "answer_md": res["answer_md"],
                "citations": [],
                "telemetry": res["telemetry"],
                "fallback_mode": bool(state.get("fallback_mode", False)),
                "grounded": True,
            }
        }

    rag = await hybrid_policy_rag_search(
        session=session,
        provider=provider,
        guard=guard,
        breaker=breaker,
        query=plan.rag_query or state["redacted_query"],
        caller_names=state.get("caller_names", ()),
    )
    return {
        "model_used": rag.model_used,
        "input_tokens": int(state.get("input_tokens", 0)) + rag.input_tokens,
        "output_tokens": int(state.get("output_tokens", 0)) + rag.output_tokens,
        "fallback_mode": rag.fallback_mode,
        "read_result": {
            "intent": "POLICY_RAG_QA",
            "title": "Campus Ordinance & Policy Search",
            "answer_md": rag.answer_md,
            "citations": [c.model_dump(mode="json") for c in rag.citations],
            "telemetry": None,
            "fallback_mode": rag.fallback_mode,
            "grounded": rag.grounded,
        },
    }


async def _write_hitl_node(state: CopilotGraphState, config: RunnableConfig) -> CopilotGraphState:
    cfg = config["configurable"]
    principal: AuthPrincipal = cfg["principal"]
    session: AsyncSession = cfg["session"]

    plan = CopilotIntentPlan.model_validate(state["plan"])
    draft = await prepare_write_proposal(
        principal=principal,
        session=session,
        plan=plan,
        redacted_query=state["redacted_query"],
    )
    # Mandatory Zero-Auto-Mutate boundary: LangGraph ALWAYS suspends at interrupt() here.
    approval = interrupt(draft)
    return {"proposal_draft": draft, "approval": dict(approval or {})}


def build_copilot_graph() -> Any:
    """Compile the LangGraph 1.2.25 HITL state machine (stateless per /plan invocation)."""
    builder: StateGraph[CopilotGraphState] = StateGraph(CopilotGraphState)
    builder.add_node("classify", _classify_node)
    builder.add_node("read_only", _read_only_node)
    builder.add_node("write_hitl", _write_hitl_node)

    builder.add_edge(START, "classify")
    builder.add_conditional_edges(
        "classify",
        _route_after_classify,
        {
            "read_only": "read_only",
            "write_hitl": "write_hitl",
        },
    )
    builder.add_edge("read_only", END)
    builder.add_edge("write_hitl", END)

    # Checkpointer used purely for interrupt() boundary inside /plan;
    # /execute is 100% stateless via Valkey ai:proposal:{id} + DELIFEQ.
    return builder.compile(checkpointer=MemorySaver())
