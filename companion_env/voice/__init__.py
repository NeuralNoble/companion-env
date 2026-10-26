"""Voice mode (M4): audio bus, pluggable TTS/STT/S2S adapters, seeded augmentation, turn-taking and voice metrics
on top of the text-mode call engine. Needs numpy (``pip install 'companion-env[voice]'``)."""

CALL_MODES = ("text_call", "voice_cascade", "voice_s2s")
VOICE_MODES = ("voice_cascade", "voice_s2s")


def resolve_mode(mode: str | None, default: str = "text_call") -> str:
    """Map a reset ``mode`` to a call mode: "api" / None use ``default`` (``EnvConfig.call_mode``)."""
    if mode in (None, "api"):
        mode = default
    if mode in ("text", "voice"):
        mode = {"text": "text_call", "voice": "voice_cascade"}[mode]
    if mode not in CALL_MODES:
        raise NotImplementedError(f"mode {mode!r} is not implemented (one of 'api', {', '.join(map(repr, CALL_MODES))})")
    return mode
