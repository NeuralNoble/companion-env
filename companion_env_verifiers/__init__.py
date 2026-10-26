"""verifiers v1 plugin id ``companion-env-verifiers``.

v1 resolves a taskset, harness or env id to a top-level importable package, so this shim re-exports the adapter
in ``companion_env.adapters.verifiers_env``. Its ``__all__`` exports exactly one Taskset, one Harness and one Env.
"""

from companion_env.adapters.verifiers_env import (
    CompanionHarness,
    CompanionTaskset,
    CompanionVerifiersEnv,
    load_environment,
)

__all__ = ["CompanionTaskset", "CompanionHarness", "CompanionVerifiersEnv", "load_environment"]
