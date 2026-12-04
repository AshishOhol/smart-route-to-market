"""Errors the pages show with st.error(str(e)) (CONTRACT.md conventions)."""


class ContractError(Exception):
    """Base class; the message is user-safe."""

    def __init__(self, message: str = ""):
        super().__init__(message)
        self.message = message


class NotFound(ContractError):
    """The person, outlet, plan, task ... does not exist."""


class NotAllowed(ContractError):
    """Outside the caller's scope or wrong role."""


class PlanLocked(ContractError):
    """Check-in attempted while the plan is Pending approval."""


class InvalidState(ContractError):
    """The object is not in a state that allows the action."""


class BadInput(ContractError):
    """Missing or invalid parameter."""


class AIError(ContractError):
    """LLM or generated SQL failed."""
