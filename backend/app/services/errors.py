class ConflictError(Exception):
    """Raised when a uniqueness constraint prevents creating or updating a resource."""


class NotFoundError(Exception):
    """Raised when a tenant-scoped resource does not exist or is not accessible."""


class ValidationDomainError(Exception):
    """Raised when a domain rule rejects a request (e.g., cross-tenant reference or lockout)."""


class ForbiddenError(Exception):
    """Raised when an authenticated user lacks permission for a specific operation."""


class AuthenticationError(Exception):
    """Raised when login credentials are invalid or the account/org is inactive."""


class LLMConfigurationError(Exception):
    """Raised when the LLM provider is not configured (e.g., missing GEMINI_API_KEY)."""


class LLMProviderError(Exception):
    """Raised when the upstream LLM request fails or returns an invalid response."""
