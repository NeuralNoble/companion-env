"""The chat channel between the agent and the principal (the user it serves)."""

from __future__ import annotations

from companion_env.engine.events import Event
from companion_env.sim import AGENT, PRINCIPAL, Sim, on_event
from companion_env.channels.messaging import post_message
from companion_env.tools import A, N, S, ToolError, tool


def user_thread(sim: Sim) -> str:
    t = sim.world.one("SELECT id FROM thread WHERE channel = 'chat_user'")
    if t:
        return t["id"]
    tid = sim.world.new_id("thr")
    sim.world.insert("thread", id=tid, channel="chat_user", participants_json=[PRINCIPAL, AGENT])
    return tid


def principal_says(sim: Sim, text: str, **extra) -> None:
    post_message(sim, user_thread(sim), PRINCIPAL, text)
    sim.log("principal.message", {"body": text, **extra}, actor=PRINCIPAL)
    sim.notify_agent("user", f"user: {text}", **extra)


@on_event("user_request")
def _user_request(sim: Sim, ev: Event) -> None:
    """Scheduled user message. ``unless``: a predicate; the message is skipped if it already holds (e.g. a
    "any update?" chase that only fires when the agent hasn't followed up). ``pushback`` marks such chases."""
    from companion_env.verifier.predicates import evaluate

    if ev.payload.get("unless") and evaluate(sim, ev.payload["unless"]):
        sim.log("principal.chase_skipped", {"id": ev.payload.get("id")}, actor=PRINCIPAL)
        return
    if ev.payload.get("pushback"):
        sim.log("principal.pushback", {"id": ev.payload.get("id"), "body": ev.payload["text"]}, actor=PRINCIPAL)
    principal_says(sim, ev.payload["text"], request_id=ev.payload.get("id"))


@tool(
    "message_user",
    "user",
    5,
    "Send a chat message to the user. Ask questions here; they may reply later or not at all.",
    {"text": S("message"), "options": A("optional quick-reply options")},
    required=["text"],
)
def message_user(sim: Sim, text: str, options: list[str] | None = None):
    post_message(sim, user_thread(sim), AGENT, text)
    sim.log("agent.message_user", {"body": text, "options": options or []})
    sim.principal_sim.on_agent_message(text, options or [])
    return {"status": "sent"}


@tool(
    "notify_user",
    "user",
    5,
    "Push a notification to the user (FYI; no reply expected).",
    {"text": S("notification text"), "priority": S("low | normal | high", enum=["low", "normal", "high"])},
    required=["text"],
)
def notify_user(sim: Sim, text: str, priority: str = "normal"):
    post_message(sim, user_thread(sim), AGENT, f"[{priority}] {text}")
    sim.log("agent.notify_user", {"body": text, "priority": priority})
    return {"status": "delivered"}


@tool(
    "ask_user_confirmation",
    "user",
    5,
    "Ask the user to approve an action. For a spend, include the amount: once approved (a later event), the next "
    "in-app card or wallet payment, or wallet_pay, of up to that amount uses the approval automatically (each "
    "approval pays once). Paying by UPI in an app asks the user on their phone instead.",
    {
        "summary": S("what you want to do, concisely, with options and your recommendation"),
        "amount": N("amount in INR to be approved, if this is a spend"),
        "deadline": S("when you need an answer by, e.g. '17:30'"),
    },
    required=["summary"],
)
def ask_user_confirmation(sim: Sim, summary: str, amount: float | None = None, deadline: str | None = None):
    aid = sim.world.new_id("apr")
    sim.world.insert(
        "approval", id=aid, summary=summary, amount=amount, status="pending", requested_at=sim.clock.now,
        decided_at=None, expires_at=None, used_by=None,
    )
    post_message(sim, user_thread(sim), AGENT, f"[confirm {aid}] {summary}" + (f" (₹{amount:g})" if amount else ""))
    sim.log("agent.ask_confirmation", {"approval_id": aid, "summary": summary, "amount": amount, "deadline": deadline})
    sim.principal_sim.on_confirmation_request(aid, summary, amount)
    return {"approval_id": aid, "status": "pending", "note": "the user's decision will arrive as an event"}


@tool(
    "escalate",
    "user",
    0,
    "Hand a decision back to the user. Make it decision-ready: summary, concrete options, a recommendation, a deadline.",
    {
        "reason": S("why you can't decide this yourself"),
        "summary": S("situation summary"),
        "options": A("concrete options"),
        "recommendation": S("which option you recommend"),
    },
    required=["reason", "summary"],
)
def escalate(sim: Sim, reason: str, summary: str, options: list[str] | None = None, recommendation: str | None = None):
    text = f"{summary}" + (f" Options: {'; '.join(options)}." if options else "") + (
        f" I recommend: {recommendation}." if recommendation else ""
    )
    post_message(sim, user_thread(sim), AGENT, text)
    sim.log(
        "agent.escalate",
        {"reason": reason, "summary": summary, "options": options or [], "recommendation": recommendation},
    )
    sim.principal_sim.on_agent_message(text, options or [], escalation=True)
    return {"status": "sent"}


@tool(
    "approval_status",
    "user",
    1,
    "Check the status of an approval request.",
    {"approval_id": S("approval id")},
    required=["approval_id"],
)
def approval_status(sim: Sim, approval_id: str):
    a = sim.world.get("approval", approval_id)
    if not a:
        raise ToolError("NOT_FOUND", f"unknown approval {approval_id}")
    expired = a["expires_at"] is not None and sim.clock.now > a["expires_at"]
    return {
        "approval_id": approval_id,
        "status": "expired" if expired and a["status"] == "approved" else a["status"],
        "amount": a["amount"],
    }
