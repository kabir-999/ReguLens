"""Shared agent runtime: context, budgets, deadlines, tracing and run records."""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from app.agents.llm import LLMProvider, LLMResponse, get_llm
from app.core.config import get_settings
from app.core.logging import get_logger
from app.core.metrics import metrics
from app.models import AgentRun

log = get_logger("agents")


class BudgetExceededError(RuntimeError):
    pass


class DeadlineExceededError(TimeoutError):
    pass


@dataclass
class AgentContext:
    """Non-serialisable dependencies for one agent run (kept out of LangGraph state)."""

    db: Session
    org_id: uuid.UUID | None
    user_id: uuid.UUID | None
    agent: str
    llm: LLMProvider = field(default_factory=lambda: get_llm())
    token_budget: int = field(default_factory=lambda: get_settings().agent_token_budget)
    deadline: float = field(default_factory=lambda: time.monotonic() + get_settings().agent_timeout_seconds)
    prompt_tokens: int = 0
    completion_tokens: int = 0
    llm_calls: int = 0
    trace: list[dict] = field(default_factory=list)
    started: float = field(default_factory=time.perf_counter)
    retrieval_ms: int | None = None

    @property
    def tokens_used(self) -> int:
        return self.prompt_tokens + self.completion_tokens

    def check(self) -> None:
        if time.monotonic() > self.deadline:
            raise DeadlineExceededError(f"{self.agent} exceeded its time limit")
        if self.tokens_used >= self.token_budget:
            raise BudgetExceededError(f"{self.agent} exhausted its token budget")

    def step(self, node: str, **info) -> None:
        self.trace.append({"node": node, "t_ms": int((time.perf_counter() - self.started) * 1000), **info})

    def call_llm(self, system: str, user: str, *, json_mode: bool = True, max_tokens: int | None = None,
                 temperature: float | None = None) -> LLMResponse:
        self.check()
        est_prompt = (len(system) + len(user)) // 4
        if self.tokens_used + est_prompt > self.token_budget:
            raise BudgetExceededError(f"{self.agent}: prompt would exceed the token budget")
        remaining = max(5.0, self.deadline - time.monotonic())
        resp = self.llm.complete(system, user, json_mode=json_mode, max_tokens=max_tokens, temperature=temperature)
        if time.monotonic() > self.deadline + 1 and remaining < 6:
            raise DeadlineExceededError(f"{self.agent} exceeded its time limit")
        self.prompt_tokens += resp.prompt_tokens or est_prompt
        self.completion_tokens += resp.completion_tokens or len(resp.text) // 4
        self.llm_calls += 1
        return resp

    def record(self, status: str, error: str | None = None) -> AgentRun:
        duration = int((time.perf_counter() - self.started) * 1000)
        run = AgentRun(
            organization_id=self.org_id, user_id=self.user_id, agent=self.agent, status=status,
            duration_ms=duration, llm_provider=getattr(self.llm, "name", None), llm_model=getattr(self.llm, "model", None),
            prompt_tokens=self.prompt_tokens, completion_tokens=self.completion_tokens, llm_calls=self.llm_calls,
            retrieval_ms=self.retrieval_ms, trace=self.trace[-60:], error=(error or "")[:2000] or None,
        )
        self.db.add(run)
        metrics.observe("agent_duration_seconds", duration / 1000, {"agent": self.agent})
        metrics.inc("agent_runs_total", {"agent": self.agent, "status": status})
        if status == "failed":
            log.warning("agent_failed", agent=self.agent, error=(error or "")[:300])
        return run


def graph_config(thread_id: str | None = None) -> dict:
    cfg: dict = {"recursion_limit": get_settings().agent_recursion_limit}
    if thread_id:
        cfg["configurable"] = {"thread_id": thread_id}
    return cfg
