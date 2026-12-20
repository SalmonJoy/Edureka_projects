"""Sanitized dependency and safety failures shared by clients and rails."""


class WorkflowError(RuntimeError):
    """An actionable failure without credentials or raw provider responses."""


class SubmissionUnknownError(WorkflowError):
    """A submission may have reached the API; automatic retry is unsafe."""


class GuardrailBlockedError(WorkflowError):
    """A deliberate safety rejection, distinct from a dependency failure."""

    def __init__(self, stage: str):
        self.stage = stage
        super().__init__("Request blocked by safety checks. Please start a new conversation with ordinary leave details.")


class GuardrailUnavailableError(WorkflowError):
    """Safety could not be established; do not continue without protection."""

    def __init__(self):
        super().__init__("Safety checks are unavailable. No further workflow action was authorized.")
