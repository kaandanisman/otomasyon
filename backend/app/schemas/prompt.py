from pydantic import BaseModel, ConfigDict, Field


class PromptCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=10_000)
