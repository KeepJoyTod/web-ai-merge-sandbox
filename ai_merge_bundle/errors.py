class BundleError(RuntimeError):
    """A user-facing bundle construction error."""


class GitCommandError(BundleError):
    """A bounded Git command failed."""

    def __init__(self, operation: str, returncode: int, stderr: bytes) -> None:
        detail = stderr.decode("utf-8", errors="replace").strip()
        if len(detail) > 1_000:
            detail = detail[:1_000] + "..."
        message = f"Git operation '{operation}' failed with exit code {returncode}"
        if detail:
            message += f": {detail}"
        super().__init__(message)
        self.operation = operation
        self.returncode = returncode
