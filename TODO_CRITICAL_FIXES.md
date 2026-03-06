# Critical Fixes for MindYarn - Phase 1 Completion
**Generated:** 2026-03-06  
**Priority:** Execute in order (highest priority first)

**Context:** Based on PROJECT_STATUS_ASSESSment.md - these are blocking gaps that prevent users from accessing implemented features.

---

## 🔴 TODO-1: Wire Memory System to API Endpoints
**Priority:** CRITICAL - Blocking  
**Effort:** 4-6 hours  
**Files:** `api/v1/endpoints/memory.py`

### Current State
```python
# All endpoints return 501 NOT implemented
@router.post("")
async def store_memory(request: MemoryStoreRequest) -> dict[str, str]:
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="Memory endpoint not yet implemented — Phase 1",
    )
```

### Required Implementation
```python
# api/v1/endpoints/memory.py

from fastapi import Depends, HTTPException
from mindyarn.memory.vector_store import VectorStore
from mindyarn.base import MemoryEntry, MemoryTier

from api.middleware.auth import get_current_user

router = APIRouter()

# Dependency injection
async def get_vector_store() -> VectorStore:
    """Get or create VectorStore instance for current user's namespace."""
    # TODO: Implement proper VectorStore lifecycle management
    # Should be created per user session or use a singleton pattern
    pass

@router.post("", status_code=status.HTTP_201_CREATED)
async def store_memory(
    request: MemoryStoreRequest,
    current_user: dict = Depends(get_current_user),
    store: VectorStore = Depends(get_vector_store),
) -> dict[str, str]:
    """Store information in the agent's memory system."""
    entry = MemoryEntry(
        content=request.content,
        tier=MemoryTier.LONG_TERM,
        namespace=current_user["namespace"],  # User-isolated namespace
        metadata=request.metadata,
    )
    
    entry_id = await store.store(
        content=entry.content,
        metadata=entry.metadata,
        importance=0.5,  # Default importance
    )
    
    return {
        "id": entry_id,
        "status": "stored",
        "namespace": entry.namespace,
    }

    
@router.post("/search", response_model=list[MemoryEntry])
async def search_memory(
    request: MemorySearchRequest,
    current_user: dict = Depends(get_current_user),
    store: VectorStore = Depends(get_vector_store),
) -> list[MemoryEntry]:
    """Search memory using semantic similarity."""
    results = await store.recall(
        query=request.query,
        limit=request.limit,
        # Filter by user namespace
    )
    
    return [
        MemoryEntry(
            id=result.id,
            content=result.entry.content,
            domain=result.entry.namespace,
            relevance_score=result.score,
            created_at=result.entry.created_at.isoisoformat(),
        )
        for result in results
    ]
```

### Acceptance Test
```python
# tests/integration/test_api_memory.py

async def test_memory_store_and_search():
    """Test storing and searching memory via API."""
    async with httpx.AsyncClient(app) as client:
        # Store memory
        store_response = await client.post(
            "/api/v1/memory",
            json={
                "content": "User prefers dark mode for interface",
                "domain": "preferences",
                "metadata": {"category": "ui"},
            },
            headers={"Authorization": f"Bearer {valid_jwt}"},
        )
        assert store_response.status_code == 201
        
        # Search memory
        search_response = await client.post(
            "/api/v1/memory/search",
            json={
                "query": "display settings",
                "limit": 5,
            },
            headers={"Authorization": f"Bearer {valid_jwt}"},
        )
        assert search_response.status_code == 200
        results = search_response.json()
        assert len(results) > 0
        assert "dark mode" in results[0]["content"].lower()
```

### Dependencies
- VectorStore must lifecycle management (singleton per user)
- User namespace isolation
- Error handling for VectorStore failures

---

## 🔴 TODO-2: Wire Master Agent to Chat Endpoint
**Priority:** CRITICAL - Blocking  
**Effort:** 6-8 hours  
**Files:** `api/v1/endpoints/chat.py`

### Current State
```python
# Returns 501 not implemented
@router.post("")
async def chat(request: ChatRequest) -> ChatResponse:
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="Chat endpoint not yet implemented — Phase 1",
    )
```

### Required Implementation
```python
# api/v1/endpoints/chat.py

from fastapi import Depends, HTTPException
from mindyarn.agents.master_agent import MasterAgent, AgentResponse
from mindyarn.agents.agent_registry import AgentRegistry
from mindyarn.memory.vector_store import VectorStore
from mindyarn.memory.context_manager import ContextManager
from api.middleware.auth import get_current_user

from typing import Optional

router = APIRouter()

# Global instances (TODO: proper lifecycle management)
_registry: Optional[AgentRegistry] = None
_master_agent: Optional[MasterAgent] = None

def get_registry() -> AgentRegistry:
    """Get or create agent registry."""
    global _registry
    if _registry is None:
        _registry = AgentRegistry()
        # Register specialized agents
        # TODO: Register PersonalAgent, BusinessAgent
    return _registry

def get_master_agent() -> MasterAgent:
    """Get or create MasterAgent instance."""
    global _master_agent
    if _master_agent is None:
        from mindyarn.base import AgentConfig
        config = AgentConfig(agent_type="master")
        _master_agent = MasterAgent(
            config,
            registry=get_registry(),
            vector_store=get_vector_store(),  # Inject memory
        )
    return _master_agent

@router.post("", response_model=ChatResponse)
async def chat(
    request: ChatRequest,
    current_user: dict = Depends(get_current_user),
    master: MasterAgent = Depends(get_master_agent),
) -> ChatResponse:
    """Process chat message through MasterAgent."""
    # Extract user info
    user_id = current_user["user_id"]
    session_id = request.session_id or f"session-{user_id}"
    
    # Process message
    response: AgentResponse = await master.process(
        request.message,
        session_id=session_id,
    )
    
    # TODO: Store interaction in episodic memory
    # TODO: Add token usage tracking
    
    return ChatResponse(
        response=response.content,
        agent_id=response.agent_id,
        session_id=session_id,
        usage={
            "tokens_used": response.metadata.get("tokens_used", 0),
            "confidence": response.confidence,
        },
    )
```

### Acceptance Test
```python
# tests/integration/test_api_chat.py

async def test_chat_with_master_agent():
    """Test chat endpoint routes to appropriate agent."""
    async with httpx.AsyncClient(app) as client:
        # Test business query
        response = await client.post(
            "/api/v1/chat",
            json={"message": "What's my revenue this month?"},
            headers={"Authorization": f"Bearer {valid_jwt}"},
        )
        assert response.status_code == 200
        data = response.json()
        assert data["agent_id"] == "business-agent"
        assert "revenue" in data["response"].lower()
        
        # Test personal query
        response = await client.post(
            "/api/v1/chat",
            json={"message": "What's on my calendar tomorrow?"},
            headers={"Authorization": f"Bearer {valid_jwt}"},
        )
        assert response.status_code == 200
        data = response.json()
        assert data["agent_id"] == "personal-agent"
```

### Dependencies
- LLM integration (LiteLLM)
- Session management
- Memory storage for conversations
- Error handling

---

## 🟠 TODO-3: Resolve Agent Implementation Conflict
**Priority:** CRITICAL - Architecture Decision  
**Effort:** 8-12 hours  
**Decision Required:** Choose ONE agent structure

### Current State
Two parallel implementations exist:
```
/agents/              # OLD - complete implementation
├── personal/
├── business/
├── tools/
└── prompts/

/mindyarn/agents/   # NEW - minimal implementation
├── master_agent.py
├── router.py
└── agent_registry.py
```

### Recommended Action: Migrate to /mindyarn/agents/
**Rationale:** 
- Aligns with package structure (`mindyarn.*`)
- Tests already reference new structure imports
- Cleaner architecture

### Migration Tasks
1. **Move PersonalAgent**
   ```bash
   # Create mindyarn/agents/personal_agent.py
   # Migrate logic from agents/personal/personal_agent.py
   # Update imports to use mindyarn.base
   # Register with AgentRegistry
   ```

2. **Move BusinessAgent**
   ```bash
   # Create mindyarn/agents/business_agent.py
   # Migrate logic from agents/business/business_agent.py
   # Update imports to use mindyarn.base
   # Register with AgentRegistry
   ```

3. **Move Tools**
   ```bash
   # Create mindyarn/agents/tools/
   # Migrate calendar.py, health_tracker.py, financial_tracker.py
   # Update imports
   ```

4. **Update Tests**
   ```bash
   # Update tests/unit/agents/test_personal_agent.py
   # Change: from agents.personal.personal_agent import PersonalAgent
   # To: from mindyarn.agents.personal_agent import PersonalAgent
   # Repeat for business_agent tests
   ```

5. **Remove Old Structure**
   ```bash
   # After migration verified:
   rm -rf agents/personal agents/business agents/tools agents/prompts
   # Update pyproject.toml to remove agents* from package discovery
   ```

### Acceptance Criteria
```python
# All tests pass with new structure
pytest tests/unit/agents/  # Should pass

# Can import from unified location
from mindyarn.agents import MasterAgent, PersonalAgent, BusinessAgent

# Agents work together
registry = AgentRegistry()
registry.register(PersonalAgent(...))
registry.register(BusinessAgent(...))
master = MasterAgent(config, registry=registry)

# Routing works
response = await master.process("Revenue query")
assert response.agent == "business"
```

---

## 🟠 TODO-4: Implement Basic Scheduler
**Priority:** HIGH - Needed for Background Jobs  
**Effort:** 12-16 hours  
**Files:** 
- `mindyarn/orchestration/scheduler.py` (NEW)
- `api/v1/endpoints/schedules.py`

### Current State
```python
# No scheduler implemented
# job_definitions.py exists but no execution engine
# /api/v1/schedules returns 501
```

### Required Implementation
```python
# mindyarn/orchestration/scheduler.py

from celery import Celery
from celery.schedules import crontab
from typing import Any, Optional
import logging

logger = logging.getLogger(__name__)

# Create Celery app
celery_app = Celery(
    "mindyarn",
    broker="redis://localhost:6379/0",
    backend="redis://localhost:6379/0",
)

class SchedulerService:
    """Celery-based job scheduler for MindYarn."""
    
    def __init__(self):
        self.app = celery_app
        
    def schedule_cron(
        self,
        task_name: str,
        cron_expr: str,
        **kwargs: Any,
    ) -> str:
        """Schedule a cron job.
        
        Args:
            task_name: Name of the task to execute
            cron_expr: Cron expression (e.g., "0 9 * * *")
            **kwargs: Additional task arguments
            
        Returns:
            Job ID
        """
        job = self.app.add_periodic_task(
            task_name,
            crontab_tab=crontab_tab(cron_expr),
            args=kwargs,
        )
        job_id = f"cron-{task_name}-{uuid.uuid4()}"
        logger.info(f"Scheduled cron job: {job_id}")
        return job_id
        
    def schedule_interval(
        self,
        task_name: str,
        interval_seconds: int,
        **kwargs: Any,
    ) -> str:
        """Schedule an interval-based job."""
        job = self.app.add_periodic_task(
            task_name,
            interval=interval_seconds,
            args=kwargs,
        )
        job_id = f"interval-{task_name}-{uuid.uuid4()}"
        logger.info(f"Scheduled interval job: {job_id}")
        return job_id
        
    def get_job_status(self, job_id: str) -> dict[str, Any]:
        """Get status of a scheduled job."""
        # TODO: Implement job status tracking
        return {
            "job_id": job_id,
            "status": "scheduled",
            "last_run": None,
        }
```

### API Endpoint
```python
# api/v1/endpoints/schedules.py

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from mindyarn.orchestration.scheduler import SchedulerService

from typing import Optional

router = APIRouter()

class ScheduleRequest(BaseModel):
    task: str
    schedule_type: str  # "cron" or "interval"
    cron: Optional[str] = None
    interval_seconds: Optional[int] = None
    
@router.post("")
async def create_schedule(request: ScheduleRequest) -> dict:
    """Create a new scheduled job."""
    scheduler = SchedulerService()
    
    if request.schedule_type == "cron":
        if not request.cron:
            raise HTTPException(400, "cron expression required")
        job_id = scheduler.schedule_cron(request.task, request.cron)
    elif request.schedule_type == "interval":
        if not request.interval_seconds:
            raise HTTPException(400, "interval_seconds required")
        job_id = scheduler.schedule_interval(request.task, request.interval_seconds)
    else:
        raise HTTPException(400, "Invalid schedule_type")
        
    return {"job_id": job_id, "status": "scheduled"}

@router.get("/{job_id}")
async def get_job_status(job_id: str) -> dict:
    """Get status of a scheduled job."""
    scheduler = SchedulerService()
    status = scheduler.get_job_status(job_id)
    return status
```

### Dependencies
- Redis server running
- Celery worker process
- Job status tracking (database or Redis)

- Job history logging

---

## 🟠 TODO-5: Add LLM Integration to Agents
**Priority:** HIGH - Needed for Agent Responses  
**Effort:** 8-12 hours  
**Files:** 
- `mindyarn/agents/llm_client.py` (NEW)
- Update `mindyarn/agents/master_agent.py`

### Current State
```python
# MasterAgent._synthesise_response() returns mock response
# No actual LLM calls
# No token tracking
```

### Required Implementation
```python
# mindyarn/agents/llm_client.py

from typing import Any, AsyncIterator, Optional
import litellm
import logging
from dataclasses import dataclass

logger = logging.getLogger(__name__)

@dataclass
class LLMResponse:
    content: str
    model: str
    tokens_used: int
    cost: float
    finish_reason: str

class LLMClient:
    """LiteLLM-based LLM client for MindYarn agents."""
    
    def __init__(
        self,
        model: str = "gpt-4",
        api_key: Optional[str] = None,
        **kwargs: Any,
    ):
        self.model = model
        self.api_key = api_key
        self.config = kwargs
        
    async def generate(
        self,
        messages: list[dict[str, str]],
        stream: bool = False,
        **kwargs: Any,
    ) -> LLMResponse:
        """Generate LLM response.
        
        Args:
            messages: Chat messages
            stream: Whether to stream response
            **kwargs: Additional LiteLLM parameters
            
        Returns:
            LLMResponse with content and metadata
        """
        try:
            response = await litellm.acompletion(
                model=self.model,
                messages=messages,
                api_key=self.api_key,
                stream=stream,
                **kwargs,
            )
            
            # Extract usage info
            usage = response.get("usage", {})
            tokens_used = usage.get("total_tokens", 0)
            
            # Calculate cost (approximate)
            cost = self._calculate_cost(tokens_used, self.model)
            
            return LLMResponse(
                content=response["choices"][0]["message"]["content"],
                model=self.model,
                tokens_used=tokens_used,
                cost=cost,
                finish_reason=response["choices"][0].get("finish_reason", "stop"),
            )
        except Exception as e:
            logger.error(f"LLM generation failed: {e}")
            raise
            
    def _calculate_cost(self, tokens: int, model: str) -> float:
        """Calculate approximate cost based on tokens and model."""
        # Approximate pricing (update with actual pricing)
        cost_per_1k_tokens = {
            "gpt-4": 0.03,
            "gpt-4-turbo": 0.01,
            "claude-3-opus": 0.015,
            "claude-3-sonnet": 0.003,
        }
        rate = cost_per_1k_tokens.get(model, 0.01)
        return (tokens / 1000) * rate
```

### Update MasterAgent
```python
# In mindyarn/agents/master_agent.py

class MasterAgent(BaseAgent):
    def __init__(
        self,
        config: AgentConfig,
        *,
        llm_client: Optional[LLMClient] = None,
        ...
    ):
        super().__init__(config)
        self._llm = llm_client or LLMClient()
        ...
    
    async def _synthesise_response(
        self,
        parsed: ParsedRequest,
        decision: RouteDecision,
        context_snippets: list[str],
    ) -> AgentResponse:
        """Synthesize response using LLM."""
        # Build prompt
        messages = [
            {"role": "system", "content": self._get_system_prompt()},
            {"role": "user", "content": parsed.raw},
        ]
        
        # Add context
        if context_snippets:
            context_msg = "Relevant context:\n" + "\n".join(context_snippets)
            messages.insert(1, {"role": "system", "content": context_msg})
        
        # Call LLM
        llm_response = await self._llm.generate(messages)
        
        return AgentResponse(
            content=llm_response.content,
            agent=decision.agent_type,
            agent_id=decision.agent_id,
            task_type=parsed.task_type,
            confidence=0.85,  # TODO: Calculate from LLM
            metadata={
                "tokens_used": llm_response.tokens_used,
                "cost": llm_response.cost,
                "model": llm_response.model,
                "routing_strategy": decision.strategy.value,
            },
            request_id=parsed.request_id,
        )
```

---

## 📋 Additional High-Priority Tasks

### TODO-6: Create Specialized Agents in New Structure
**Priority:** HIGH  
**Effort:** 16-20 hours  
**Dependencies:** TODO-3

After resolving agent structure conflict (TODO-3), create PersonalAgent and BusinessAgent in `/mindyarn/agents/` following the pattern from old implementation but using new base classes.

### TODO-7: Add Agent Status API Endpoint
**Priority:** MEDIUM  
**Effort:** 4-6 hours  
**Files:** `api/v1/endpoints/agents.py`

Implement:
- `GET /api/v1/agents` - List all agents
- `GET /api/v1/agents/{id}` - Get agent details
- `GET /api/v1/agents/{id}/status` - Get agent status

### TODO-8: Add Workflow API Endpoints
**Priority:** LOW (Phase 2 feature)  
**Effort:** 8-12 hours  
**Files:** `api/v1/endpoints/workflows.py`

Wire workflow engine when implemented in Phase 2.

### TODO-9: Create Integration Tests
**Priority:** MEDIUM  
**Effort:** 8-12 hours  
**Files:** 
- `tests/integration/test_api_memory.py`
- `tests/integration/test_api_chat.py`

Test full API flows for memory and chat endpoints.

---

## ✅ Definition of Done

### Immediate Sprint (Week 1-2)
1. ✅ TODO-1: Wire memory to API (4-6 hours)
2. ✅ TODO-2: Wire agents to chat API (6-8 hours)
3. ✅ TODO-3: Resolve agent structure (8-12 hours)

4. ✅ TODO-9: Integration tests (8-12 hours)

### Week 2-3
5. ✅ TODO-4: Implement scheduler (12-16 hours)
6. ✅ TODO-5: Add LLM integration (8-12 hours)
7. ✅ TODO-6: Create specialized agents (16-20 hours)
8. ✅ TODO-7: Agent status API (4-6 hours)

### Week 3 (If needed)
9. ✅ TODO-8: Workflow API stubs (2-4 hours)
10. ✅ Update documentation

---

## 🎯 Success Criteria

After completing these tasks:
- ✅ Users can store and retrieve memories via API
- ✅ Users can chat with agents via API
- ✅ MasterAgent routes to correct specialized agent
- ✅ Agents generate real LLM responses
- ✅ Background jobs can be scheduled
- ✅ All integration tests pass
- ✅ Documentation updated

**Estimated completion time:** 2-3 weeks

**Result:** Phase 1 will be 95% complete and ready for Phase 2
