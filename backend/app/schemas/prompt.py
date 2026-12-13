from pydantic import BaseModel, ConfigDict, Field


class PromptCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=10_000)
    # Names of files already uploaded to the project (uploads arrive in Sprint 4).
    uploads: list[str] = Field(default_factory=list, max_length=200)
