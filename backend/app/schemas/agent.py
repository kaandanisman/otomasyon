from pydantic import BaseModel, ConfigDict


class AgentRead(BaseModel):
    """Public view of an agent card (what the office UI needs)."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    room: str
    avatar: str
    runtime: str
    capabilities: list[str]
    reads: list[str]
    writes: list[str]
    workers: int
