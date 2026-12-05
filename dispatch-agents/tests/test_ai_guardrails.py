"""Tests for the shared AI client: budget, metrics, guarded model, asker and queue."""

import threading
import uuid
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime
from typing import Any

import pytest
from bixi_common.domain.station import Station

from bixi_dispatch_agents.domain.chat_reply import ChatReply
from bixi_dispatch_agents.domain.model_option import ModelOption
from bixi_dispatch_agents.domain.tender import Tender
from bixi_dispatch_agents.domain.tender_bid import TenderBid
from bixi_dispatch_agents.domain.tool_call import ToolCall
from bixi_dispatch_agents.ports.model_blocked_error import ModelBlockedError
from bixi_dispatch_agents.ports.model_unavailable_error import ModelUnavailableError
from bixi_dispatch_agents.services.ai_budget import AiBudget
from bixi_dispatch_agents.services.ai_metrics import AiMetrics
from bixi_dispatch_agents.services.ai_queue import AiQueue
from bixi_dispatch_agents.services.asker_trade_advisor import AskerTradeAdvisor
from bixi_dispatch_agents.services.guarded_chat_model import GuardedChatModel
from bixi_dispatch_agents.services.model_asker import ModelAsker

DAY = date(2026, 12, 3)


class Clock:
    """A monotonic clock moved by hand."""

    def __init__(self) -> None:
        """Start at zero."""
        self.now = 0.0

    def __call__(self) -> float:
        """Give the time."""
        return self.now


class ReplyModel:
    """Answers from a list of replies or errors, and records what it was sent."""

    def __init__(self, *replies: ChatReply | Exception) -> None:
        """Initialize the model.

        Args:
            *replies: One per request.
        """
        self.replies = list(replies)
        self.seen: list[list[Mapping[str, Any]]] = []

    def chat(
        self, messages: Sequence[Mapping[str, Any]], tools: Sequence[Mapping[str, Any]]
    ) -> ChatReply:
        """Return the next reply."""
        self.seen.append(list(messages))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def answer(arguments: Any, cost: float | None = None) -> ChatReply:
    """Build a reply that calls the answer tool.

    Args:
        arguments: The call's arguments.
        cost: What the provider reported, if anything.

    Returns:
        The reply.
    """
    return ChatReply("", (ToolCall("answer", arguments, "c1"),), 1000, 100, 120.0, cost)


def setup(
    *replies: ChatReply | Exception, tokens_per_minute: int = 100_000, cost_cap: float = 1.0
) -> tuple[ModelAsker, ReplyModel, AiMetrics, AiBudget, Clock]:
    """Build an asker over a scripted model.

    Args:
        *replies: The model's replies.
        tokens_per_minute: The budget's token limit.
        cost_cap: The budget's daily cap.

    Returns:
        The asker, model, metrics, budget and clock.
    """
    clock = Clock()
    budget = AiBudget(tokens_per_minute, cost_cap, 10.0, 2, 60, clock, lambda: DAY)
    metrics = AiMetrics("node-1", "m via host", clock, lambda: DAY)
    model = ReplyModel(*replies)
    guarded = GuardedChatModel(model, budget, metrics, "ask", "m via host", 1.0, 2.0)
    return ModelAsker(guarded, metrics), model, metrics, budget, clock


SCHEMA = {
    "type": "object",
    "properties": {"keep": {"type": "boolean"}, "reason": {"type": "string"}},
    "required": ["keep", "reason"],
}


def test_ask_returns_checked_data_and_counts_tokens_cost_and_latency() -> None:
    """A valid answer comes back as data, with the provider's cost or else the prices'."""
    asker, model, metrics, _, _ = setup(
        answer({"keep": True, "reason": "fine"}, cost=0.002),
        answer('{"keep": false, "reason": "x"}'),
    )

    first = asker.ask("plan_review", "Review it.", {"moves": [1, 2], "day": DAY}, SCHEMA)
    second = asker.ask("plan_review", "Review it.", {}, SCHEMA)
    stats = metrics.snapshot()

    assert first is not None and first.data == {"keep": True, "reason": "fine"}
    assert first.model == "m via host" and first.attempts == 1
    assert second is not None and second.data["keep"] is False
    assert '"day": "2026-12-03"' in model.seen[0][1]["content"]
    # 1,000 prompt tokens at $1/M and 100 completion tokens at $2/M is $0.0012.
    assert stats.cost_usd == pytest.approx(0.002 + 0.0012)
    assert (stats.calls, stats.asks, stats.fallbacks) == (2, 2, 0)
    assert stats.calls_by_task == {"plan_review": 2}
    assert stats.calls_last_minute == 2 and stats.tokens_last_minute == 2200
    assert stats.p50_ms == 120.0 and stats.fallback_rate == 0.0


def test_an_invalid_answer_is_retried_once_with_the_error_then_falls_back() -> None:
    """The model sees what was wrong, and two invalid answers leave it to the rules."""
    asker, model, metrics, _, _ = setup(answer({"keep": "yes"}), answer({"keep": True}))

    result = asker.ask("plan_review", "Review it.", {}, SCHEMA)

    assert result is None
    assert "Error: missing required arguments: reason" in model.seen[1][-1]["content"]
    stats = metrics.snapshot()
    assert stats.fallbacks == 1 and stats.fallback_reasons == {"invalid": 1}


def test_a_json_text_answer_is_accepted() -> None:
    """A model that writes the JSON as text, rather than calling the tool, still counts."""
    asker, _, _, _, _ = setup(ChatReply('{"keep": true, "reason": "ok"}', (), 10, 5, 50.0))

    result = asker.ask("plan_review", "Review it.", {}, SCHEMA)

    assert result is not None and result.data["keep"] is True


def test_choose_only_accepts_an_offered_option() -> None:
    """An option outside the list is an error, and the retry's valid choice is returned."""
    options = [ModelOption("a", "Award to plateau"), ModelOption("b", "Award to downtown")]
    asker, model, _, _, _ = setup(
        answer({"option": "z", "reason": "closest"}), answer({"option": "b", "reason": "closest"})
    )

    choice = asker.choose("trade", "Pick the bid.", {"station": "s1"}, options)

    assert choice is not None and (choice.option_id, choice.reason) == ("b", "closest")
    assert '"options": [{"id": "a"' in model.seen[0][1]["content"]
    assert asker.choose("trade", "Pick.", {}, []) is None


def test_failures_open_the_breaker_and_a_success_closes_it() -> None:
    """Two failures in a row pause the model, and after the cooldown one call is tried."""
    asker, model, metrics, budget, clock = setup(
        ModelUnavailableError("timed out"),
        ModelUnavailableError("refused"),
        answer({"keep": True, "reason": "ok"}),
    )

    assert asker.ask("t", "i", {}, SCHEMA) is None
    assert asker.ask("t", "i", {}, SCHEMA) is None
    assert budget.breaker_open and asker.ask("t", "i", {}, SCHEMA) is None
    assert len(model.seen) == 2
    clock.now = 61
    assert asker.ask("t", "i", {}, SCHEMA) is not None
    assert not budget.breaker_open
    stats = metrics.snapshot()
    assert stats.fallback_reasons == {"timeout": 1, "unavailable": 1, "breaker_open": 1}
    assert (stats.calls, stats.failures, stats.asks, stats.fallbacks) == (3, 2, 4, 3)


def test_the_token_budget_and_cost_caps_block_calls() -> None:
    """Over the per-minute tokens the model waits a minute, and over the cap it stops."""
    asker, model, _, budget, clock = setup(
        answer({"keep": True, "reason": "ok"}),
        answer({"keep": True, "reason": "ok"}, cost=5.0),
        tokens_per_minute=1000,
        cost_cap=1.0,
    )

    asker.ask("t", "i", {}, SCHEMA)
    assert budget.blocked() == "tokens_per_minute"
    clock.now = 61
    asker.ask("t", "i", {}, SCHEMA)
    clock.now = 200
    assert budget.blocked() == "cost_cap"
    with pytest.raises(ModelBlockedError):
        GuardedChatModel(model, budget, AiMetrics("x", None), "t", "m").chat([], [])
    budget2 = AiBudget(10**6, 5.0, 2.0, 3, 60, Clock(), lambda: DAY)
    budget2.set_others_cost(2.5)
    assert budget2.blocked() == "cluster_cost_cap"


def test_no_model_always_falls_back() -> None:
    """Without a key every ask is answered by the rules, and counted so."""
    metrics = AiMetrics("node-1", None, Clock(), lambda: DAY)
    asker = ModelAsker(None, metrics)

    assert not asker.enabled and asker.ask("t", "i", {}, SCHEMA) is None
    assert metrics.snapshot().fallback_reasons == {"no_model": 1}


def test_metrics_restart_at_midnight_and_continue_after_a_restart() -> None:
    """A stored row seeds today's counters, and a new day starts from zero."""
    days = [DAY]
    metrics = AiMetrics("node-1", "m", Clock(), lambda: days[0])
    metrics.record_call("t", 10, 5, 100.0, 0.5, True)
    stored = metrics.snapshot()

    restarted = AiMetrics("node-1", "m", Clock(), lambda: days[0])
    restarted.seed(stored)
    restarted.record_call("t", 10, 5, 100.0, 0.25, True)
    assert restarted.snapshot().calls == 2 and restarted.snapshot().cost_usd == 0.75
    days[0] = date(2026, 12, 4)
    assert restarted.snapshot().calls == 0


def test_queue_never_blocks_and_drops_when_full() -> None:
    """A full queue drops the job and counts it, and a failing job does not stop the rest."""
    metrics = AiMetrics("node-1", "m", Clock(), lambda: DAY)
    jobs = AiQueue(metrics, workers=1, size=2)
    done: list[str] = []

    def fail() -> None:
        raise RuntimeError("bug")

    assert jobs.submit("t", fail) and jobs.submit("t", lambda: done.append("b"))
    assert not jobs.submit("t", lambda: done.append("c"))
    jobs.run_pending()

    assert done == ["b"] and metrics.snapshot().fallback_reasons == {"queue_full": 1}


def test_queue_workers_run_jobs_off_the_calling_thread() -> None:
    """Started workers run a job on their own thread."""
    jobs = AiQueue(AiMetrics("node-1", "m"), workers=1, size=2)
    stop = threading.Event()
    ran = threading.Event()
    threads: list[str] = []

    def job() -> None:
        threads.append(threading.current_thread().name)
        ran.set()

    jobs.start(stop)
    jobs.submit("t", job)
    assert ran.wait(5)
    stop.set()
    assert threads == ["ai-0"]


def test_accents_reach_the_model_as_text_and_escapes_in_answers_are_decoded() -> None:
    """A station like Côte-Ste-Catherine is never sent or stored as an escape."""
    station = Station("s1", "Côte-Ste-Catherine / Darlington", "Côte-des-Neiges", 45.5, -73.6)
    bid = TenderBid("cdn", "s2", 6, 410.0)
    posted = datetime.now(UTC)
    tender = Tender(DAY, uuid.UUID(int=1), "plateau", "bikes", "s1", 6, posted, bids=(bid,))
    # The model echoes an escape it saw elsewhere, as JSON text, so its parsed reason holds one.
    reply = r'{"option": "cdn", "reason": "C\\u00f4te-des-Neiges is 410 m away \\ud83d\\ude9a"}'
    asker, model, _, _, _ = setup(answer(reply))

    choice = AskerTradeAdvisor(asker).advise(tender, {"s1": station})

    assert "Côte-Ste-Catherine" in model.seen[0][1]["content"]
    assert "\\u00f4" not in model.seen[0][1]["content"]
    assert choice is not None
    assert choice.reason == "Côte-des-Neiges is 410 m away 🚚"
    review = {"moves": [{"reason": "Mont-Royal \\u00e0 pied"}], "keep": True}
    assert ModelAsker.unescape(review) == {
        "moves": [{"reason": "Mont-Royal à pied"}],
        "keep": True,
    }


def test_a_guardrail_logs_once_when_it_starts_and_stops_blocking(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The rules taking over at a cap is logged once, and again when requests resume."""
    budget = AiBudget(10**6, 5.0, 2.0, 3, 60, Clock(), lambda: DAY)
    budget.set_others_cost(2.5)
    with caplog.at_level("INFO", logger="bixi_dispatch_agents.services.ai_budget"):
        assert budget.blocked() == "cluster_cost_cap"
        assert budget.blocked() == "cluster_cost_cap"
        budget.set_others_cost(0.0)
        assert budget.blocked() is None
    messages = [record.getMessage() for record in caplog.records]
    assert len(messages) == 2
    assert messages[0].startswith("Model requests blocked by cluster_cost_cap")
    assert messages[1] == "Model requests allowed again after cluster_cost_cap"
