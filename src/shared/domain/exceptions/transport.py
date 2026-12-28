"""Transport exception hierarchy distinguishing transient, permanent and revoked failures."""


class RequestFailedError(Exception):
    """Base class for outbound HTTP request failures."""


class TransientRequestError(RequestFailedError):
    """Network failure or server error (5xx) that may succeed on retry."""


class PermanentRequestError(RequestFailedError):
    """Client error (4xx other than 401/403) that retrying will not fix."""


class RevokedInstallationError(RequestFailedError):
    """The installation was revoked or refused (HTTP 401/403)."""
