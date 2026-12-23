class ConflictError(Exception):
    """Raised when a uniqueness constraint prevents creating or updating a resource."""


class NotFoundError(Exception):
    """Raised when a tenant-scoped resource does not exist or is not accessible."""


class ValidationDomainError(Exception):
    """Raised when a domain rule rejects a request (e.g., cross-tenant reference or lockout)."""


class AuthenticationError(Exception):
    """Raised when login credentials are invalid or the account/org is inactive."""
