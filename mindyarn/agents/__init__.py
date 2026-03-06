"""mindyarn.agents – Master Agent and supporting infrastructure.

This package provides the Master Agent (primary user interface and
orchestration point), the Agent Registry (lifecycle management), the
Router (domain-based request routing), and the specialist agents.

Public API
----------
Classes:
    MasterAgent, AgentRegistry, Router, PersonalAgent, BusinessAgent

Data containers:
    ParsedRequest, AgentResponse, RouteDecision, RegistryEntry

Enumerations:
    TaskType, RoutingStrategy

Exceptions:
    RoutingError, RegistryError

Example::

    from mindyarn.agents import MasterAgent, AgentRegistry, Router
    from mindyarn.base import AgentConfig

    registry = AgentRegistry()
    router = Router(registry)
    config = AgentConfig(agent_type="master")
    master = MasterAgent(config, router=router, registry=registry)

    await master.initialize()
    response = await master.process("What's my revenue this month?")
    assert "revenue" in response.content.lower()
"""

from mindyarn.agents.agent_registry import AgentRegistry, RegistryEntry, RegistryError
from mindyarn.agents.business_agent import BusinessAgent
from mindyarn.agents.master_agent import AgentResponse, MasterAgent, ParsedRequest, TaskType
from mindyarn.agents.personal_agent import PersonalAgent
from mindyarn.agents.router import RouteDecision, Router, RoutingError, RoutingStrategy

__all__ = [
    # Master agent
    "MasterAgent",
    "AgentResponse",
    "ParsedRequest",
    "TaskType",
    # Registry
    "AgentRegistry",
    "RegistryEntry",
    "RegistryError",
    # Router
    "Router",
    "RouteDecision",
    "RoutingError",
    "RoutingStrategy",
    # Specialist agents
    "PersonalAgent",
    "BusinessAgent",
]
