from typing import Annotated

from fastapi import APIRouter, Depends

from app.agents.cards import AgentRegistry
from app.api.deps import get_registry
from app.schemas.agent import AgentRead

router = APIRouter(prefix="/api/agents", tags=["agents"])


@router.get("", response_model=list[AgentRead])
def list_agents(registry: Annotated[AgentRegistry, Depends(get_registry)]) -> list[AgentRead]:
    return [AgentRead.model_validate(card) for card in registry.all()]
