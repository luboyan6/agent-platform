"""Safe errors shared by the upstream boundary and MCP tools."""


class BudgetError(ValueError):
    """A fixed error code; never include upstream bodies or exception text."""
