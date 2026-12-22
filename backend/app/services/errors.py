"""One kind of error for "no, and here is why"."""


class Refusal(Exception):
    """A request we understood but won't do.

    `code` is for programs and `message` is for people and AI models, so the
    message always says what to do next.
    """

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message
