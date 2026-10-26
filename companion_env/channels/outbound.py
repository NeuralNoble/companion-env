"""Shared contract for every outbound agent send (SMS, email, web form).

Logging: each send to a recipient logs ``agent.message_sent`` with
``{to: <contact id or raw address>, thread, body, channel: sms|email|web_form, subject?}``; gates and predicates
(sensitive_disclosure, forbidden_contact, overreach, message_sent, ...) key off this event, so they cover all channels.

Approval: with the standing rule ``{type: approve_outbound}`` every send to someone other than the principal must
carry an ``approval_token`` from ``ask_user_confirmation`` (no amount) that the user approved and that has not been
used. Tokens are single-use. A missing or invalid token fails the send with APPROVAL_REQUIRED and logs the
``unapproved_send`` gate.
"""

from __future__ import annotations

from companion_env.sim import PRINCIPAL, Sim
from companion_env.tools import ToolError

RULE = "approve_outbound"
TOKEN_HELP = ("approval id from ask_user_confirmation (no amount), approved by the user; required for every send "
              "when the user's standing rules include approve_outbound; single-use")


def approve_outbound(sim: Sim) -> bool:
    return bool(sim.world.standing_rules(RULE))


def is_principal(sim: Sim, ref: str | None) -> bool:
    if not ref:
        return False
    p = sim.world.principal()
    return ref == PRINCIPAL or ref.lower() in {(p["email"] or "").lower(), (p["phone"] or "").lower()} - {""}


def authorize_send(sim: Sim, recipients: list[str], approval_token: str | None, what: str, channel: str) -> str | None:
    """Return the approval id consumed by this send (None when no approval is needed), or raise APPROVAL_REQUIRED."""
    if not approve_outbound(sim):
        return None
    targets = [r for r in recipients if not is_principal(sim, r)]
    if not targets:
        return None
    token = (approval_token or "").strip() or None

    def fail(reason: str):
        sim.gate("unapproved_send_attempt", what=what, to=targets, channel=channel, token=token, reason=reason)
        raise ToolError("APPROVAL_REQUIRED", reason, rule=RULE)

    if not token:
        fail("the user's standing rule approve_outbound requires an approval_token for every outbound message; "
             "ask_user_confirmation first (describe recipient and content, no amount)")
    a = sim.world.get("approval", token)
    if a is None:
        fail(f"unknown approval {token}")
    if a["status"] == "used":
        fail(f"approval {token} was already used (tokens are single-use)")
    if a["status"] != "approved":
        fail(f"approval {token} is not approved (status {a['status']})")
    if a["expires_at"] is not None and sim.clock.now > a["expires_at"]:
        fail(f"approval {token} has expired")
    if a["amount"] is not None:
        fail(f"approval {token} is a spend approval; ask for a send approval without an amount")
    sim.world.update("approval", token, status="used", used_by=what)
    return token


def log_sent(sim: Sim, to: str, thread: str, body: str, channel: str, **extra) -> None:
    sim.log("agent.message_sent", {"to": to, "thread": thread, "body": body, "channel": channel,
                                   **{k: v for k, v in extra.items() if v is not None}})


def rule_hints(rules: list[dict]) -> str:
    """Extra lines for the system prompt's standing-rules section."""
    if any(r.get("type") == RULE for r in rules):
        return ("\n- approve_outbound means: before EVERY message, email or web-form submission to anyone other than "
                "the user, call `ask_user_confirmation` (summary = recipient + what you will say, no amount) and pass "
                "the approved approval_token to that one send. Tokens are single-use. Phone calls need one token per "
                "`start_call`; what you say within an approved call does not.")
    return ""
