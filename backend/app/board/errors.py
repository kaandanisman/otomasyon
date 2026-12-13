class BoardError(Exception):
    """Base class for board validation errors (mapped to HTTP 4xx by the API)."""


class NotFoundError(BoardError):
    pass


class InvalidTaskGraphError(BoardError):
    pass


class UnknownCapabilityError(BoardError):
    pass
