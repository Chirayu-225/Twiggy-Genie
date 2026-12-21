"""One error type for business rules. The API turns it into JSON; the MCP tools will too."""


class CommerceError(Exception):
    def __init__(self, status_code: int, code: str, message: str, **details: object) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details

    def to_dict(self) -> dict[str, object]:
        return {"code": self.code, "message": self.message, **self.details}
