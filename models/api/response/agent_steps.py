from pydantic import BaseModel

from models.events.agent_step import AgentStep


class AgentStepListResponse(BaseModel):
    items: list[AgentStep]
