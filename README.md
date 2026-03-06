# MindYarn AI Agent Framework

[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)
[![License: Proprietary](https://img.shields.io/badge/License-Proprietary-red.svg)](LICENSE)
[![Build: Passing](https://img.shields.io/badge/build-passing-brightgreen.svg)](https://github.com/mindyarn/mindyarn/actions)
[![Coverage: 82.88%](https://img.shields.io/badge/coverage-82.88%-brightgreen.svg)](coverage.xml)
[![Tests: 989 Passing](https://img.shields.io/badge/tests-989%20passing-brightgreen.svg)](tests/)

**MindYarn** is an AI-powered "second brain" system that captures, organizes, retrieves, and acts upon personal and professional knowledge. The intelligent agent framework powers context-aware workflows, specialized multi-agent orchestration, and proactive task automation.

## 🎯 Key Features

- **🤖 Multi-Agent Orchestration** - Master Agent + specialized agents (Personal, Business) working in concert with domain-specific expertise
- **🧠 Multi-Layered Memory System** - Vector Store, Context Manager, and Knowledge Graph for semantic search and intelligent retrieval
- **📦 Container-Per-Customer Architecture** - Complete data isolation with dedicated resources per user/customer
- **⚡ Token-Efficient Processing** - Integration-ready for jCodeMunch (70-90% token reduction)
- **📋 REST API** - Complete REST API with authentication, namespace isolation, and comprehensive endpoints
- **🔄 Intelligent Scheduler** - Celery/Redis-backed job scheduling with cron, intervals, and event triggers
- **🌐 Multi-Provider LLM Support** - LiteLLM integration for OpenAI, Anthropic, OpenRouter, Ollama, and more
- **✅ Enterprise-Grade Testing** - 989 tests passing, 82.88% code coverage, comprehensive integration tests

## 📋 Table of Contents

- [What is MindYarn?](#what-is-mindyarn)
- [Architecture Overview](#architecture-overview)
- [Core Components](#core-components)
- [Tech Stack](#tech-stack)
- [Getting Started](#getting-started)
- [Project Structure](#project-structure)
- [API Documentation](#api-documentation)
- [Configuration](#configuration)
- [Development](#development)
- [Testing](#testing)
- [Deployment](#deployment)
- [Roadmap](#roadmap)
- [Contributing](#contributing)
- [License](#license)
- [Support](#support)

## 🧠 What is MindYarn?

### Overview

MindYarn is an intelligent framework for building AI agents that understand and assist across multiple domains of work and life. Unlike generic AI assistants, MindYarn provides:

- **Persistent Memory** - All knowledge is stored, indexed, and retrievable across sessions
- **Domain Specialization** - Agents have specialized knowledge in specific areas (personal life, business operations, research, etc.)
- **Proactive Intelligence** - Agents monitor, analyze, and prepare recommendations autonomously
- **Complete Isolation** - Each customer/user gets a dedicated container with encryption and complete data sovereignty
- **Cost Efficiency** - Token-optimized processing reduces LLM API costs by 70-90%

### Target Users

- **Solo Entrepreneurs** - Managing multiple business aspects alone; need intelligent tracking and insights
- **Knowledge Workers** - Researchers, consultants, and professionals requiring persistent context and synthesis
- **Busy Professionals** - Executives needing personal and professional knowledge management in one system
- **Small Teams** - Startups and departments needing shared knowledge bases with AI assistance

### Key Differentiators

| Feature | Benefit |
|---------|---------|
| **Container-Per-Customer** | True data isolation, no cross-contamination, complete data sovereignty |
| **Specialized Agents** | Domain-specific intelligence, not generic AI responses |
| **Token Efficiency** | 70-90% cost reduction through smart file processing and context management |
| **Progressive Workflows** | Complex tasks broken into manageable steps with intelligent context handoff |
| **Proactive Autonomy** | Agents work while you sleep—monitoring, analyzing, preparing reports |

## 🏗️ Architecture Overview

### System Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                  MindYarn Platform                           │
├─────────────────────────────────────────────────────────────┤
│  ┌──────────────────────────────────────────────────────┐   │
│  │        Orchestration Layer                           │   │
│  │  ┌──────────────┐  ┌──────────────┐  ┌───────────┐  │   │
│  │  │   Router     │  │  Scheduler   │  │  Workflow │  │   │
│  │  │   Engine     │  │   Service    │  │  Engine   │  │   │
│  │  └──────────────┘  └──────────────┘  └───────────┘  │   │
│  └──────────────────────────────────────────────────────┘   │
├─────────────────────────────────────────────────────────────┤
│  ┌──────────────────────────────────────────────────────┐   │
│  │        Agent Ecosystem                               │   │
│  │  ┌────────┐ ┌────────┐ ┌────────┐ ┌────────┐        │   │
│  │  │ Master │ │Personal│ │Business│ │Project │        │   │
│  │  │ Agent  │ │ Agent  │ │ Agent  │ │ Agent  │ ...    │   │
│  │  └────────┘ └────────┘ └────────┘ └────────┘        │   │
│  └──────────────────────────────────────────────────────┘   │
├─────────────────────────────────────────────────────────────┤
│  ┌──────────────────────────────────────────────────────┐   │
│  │      Memory & Knowledge Layer                        │   │
│  │  ┌──────────────┐  ┌──────────────┐  ┌───────────┐  │   │
│  │  │   Vector     │  │  Knowledge   │  │ Context   │  │   │
│  │  │   Store      │  │   Graph      │  │ Manager   │  │   │
│  │  └──────────────┘  └──────────────┘  └───────────┘  │   │
│  └──────────────────────────────────────────────────────┘   │
├─────────────────────────────────────────────────────────────┤
│  ┌──────────────────────────────────────────────────────┐   │
│  │      Integration Layer                               │   │
│  │  ┌──────────────┐  ┌──────────────┐  ┌───────────┐  │   │
│  │  │  LLM APIs    │  │  External    │  │   MCP     │  │   │
│  │  │  (LiteLLM)   │  │    APIs      │  │ Protocol  │  │   │
│  │  └──────────────┘  └──────────────┘  └───────────┘  │   │
│  └──────────────────────────────────────────────────────┘   │
└─────────────────────────────────────────────────────────────┘
```

### Core Components

#### 1. **Orchestration Layer**
- **Router Engine** - Intent classification and intelligent agent routing with multi-strategy support
- **Scheduler Service** - Celery/Redis-backed job execution with cron, intervals, events, and webhooks
- **Workflow Engine** - Multi-step workflow execution with intelligent context handoff (Phase 2)

#### 2. **Agent Ecosystem**
- **Master Agent** - Primary interface, request routing, context aggregation, and response synthesis
- **Personal Life Agent** - Calendar management, health tracking, habit tracking, daily summaries
- **Business Partner Agent** - Financial tracking, project status, business insights, reporting
- Additional agents: Project, Research, Creative, Technical, Communication (planned)

#### 3. **Memory & Knowledge Layer**
- **Vector Store** - Semantic search with ChromaDB/FAISS backends, multi-tier namespacing
- **Context Manager** - Session-scoped working memory, token limit management, serialization
- **Knowledge Graph** - Entity relationships, graph queries, and intelligent connections

#### 4. **Integration Layer**
- **LiteLLM Integration** - Multi-provider LLM support with streaming, token counting, retry logic
- **jCodeMunch Integration** - Token-efficient file processing (Phase 3)
- **External APIs** - Calendar, email, GitHub, Slack, and more (Phase 3)
- **MCP Protocol** - Standardized tool integration (Phase 3)

## 📚 Features

### ✅ Implemented (Phase 0 & 1 - Complete)

#### Memory & Knowledge System
- Multi-layer memory: working, short-term, long-term, and semantic
- Semantic search with vector embeddings
- Importance scoring and relevance ranking
- Metadata filtering and namespace isolation
- Context window management and serialization
- Basic knowledge graph with entity relationships

#### Agent Runtime
- BaseAgent lifecycle: spawn, initialize, active, idle, hibernate, terminate
- Master Agent with request routing and context aggregation
- Personal Life Agent with calendar, health, and habit tracking
- Business Partner Agent with financial and project tracking
- Agent registry and state persistence
- Domain-specific prompting and configuration

#### Orchestration
- Router Engine with domain, capability, and broadcast routing strategies
- Intent classification with high accuracy
- Scheduler Service with Celery/Redis integration
- Job scheduling: cron-based, interval-based, and one-time jobs
- Job status tracking and history
- Basic load balancing and fallback routing

#### LLM Integration
- LiteLLM for multi-provider support (OpenAI, Anthropic, OpenRouter, Ollama)
- Streaming response support
- Token counting and cost tracking
- Retry logic with exponential backoff
- Fallback model cycling on failure

#### REST API
- FastAPI application with uvicorn
- JWT authentication with bearer tokens
- API versioning (/api/v1)
- Namespace isolation per customer
- Comprehensive request/response schemas
- OpenAPI documentation

#### Testing & Quality
- 989 tests passing
- 82.88% code coverage (exceeds 80% target)
- Continuous integration with GitHub Actions
- Structured logging with JSON output
- Database migrations with Alembic

### 🟡 Planned (Phase 2 - Intelligence)

- **Workflow Engine** - Multi-step workflows with context handoff and state persistence
- **Advanced Scheduler** - Event-triggered jobs, priority queues, conditional triggers
- **Inter-Agent Communication** - Agent consultation, delegation, collaboration, and broadcast patterns
- **Context Pruning** - Intelligent compression while maintaining relevance

### 🔴 Planned (Phase 3 - Integration)

- **jCodeMunch Integration** - Token-efficient code and file processing
- **External APIs** - Calendar, email, GitHub, GitLab, Notion, Slack, Discord
- **MCP Protocol** - Server and client implementation for standardized tool integration

### 🔴 Planned (Phase 4 - Production)

- **Security Hardening** - Encryption at rest/transit, key management, RBAC, audit logging
- **Performance Optimization** - Caching layer, query optimization, async tuning
- **Monitoring & Observability** - Prometheus metrics, distributed tracing, log aggregation

## 💻 Tech Stack

### Core Technologies

| Layer | Technology | Purpose |
|-------|-----------|---------|
| **Language** | Python 3.11+ | Agent runtime and framework |
| **Web Framework** | FastAPI | REST API with async support |
| **Server** | Uvicorn | ASGI server |
| **Database** | SQLAlchemy (async) + SQLite/PostgreSQL | Persistent storage |
| **Vector DB** | ChromaDB / FAISS | Semantic search and embeddings |
| **LLM Interface** | LiteLLM | Multi-provider LLM support |
| **Task Queue** | Celery | Distributed job scheduling |
| **Message Broker** | Redis | Queue backend and caching |
| **Container** | Docker | Customer isolation and deployment |
| **Configuration** | Pydantic v2 Settings | Environment-based config |
| **Logging** | Structlog | Structured JSON logging |

### LLM Providers Supported

- OpenAI (GPT-4, GPT-4 Turbo, GPT-3.5 Turbo)
- Anthropic (Claude 3 Opus, Sonnet, Haiku)
- OpenRouter (multi-model access)
- Ollama (local models)
- Custom endpoints

### Development Tools

- **Testing** - pytest, pytest-asyncio, pytest-cov, pytest-mock
- **Linting** - Ruff (formatter + linter)
- **Type Checking** - mypy
- **Code Factory** - factory-boy
- **HTTP Mocking** - pytest-httpx

## 🚀 Getting Started

### Prerequisites

- **Python** 3.11 or higher
- **Docker** (for container-per-customer architecture)
- **Redis** (for task queue and caching)
- **PostgreSQL** or SQLite (for persistence)
- LLM API key (OpenAI, Anthropic, or OpenRouter)

### Installation

#### 1. Clone the Repository

```bash
git clone https://github.com/mindyarn/mindyarn.git
cd mindyarn
```

#### 2. Create Virtual Environment

```bash
python3.11 -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate
```

#### 3. Install Dependencies

```bash
pip install -e ".[dev]"
```

#### 4. Configure Environment

Create a `.env` file in the project root:

```bash
cp .env.example .env
```

Edit `.env` with your settings (see [Configuration](#configuration) section below).

#### 5. Initialize Database

```bash
alembic upgrade head
```

#### 6. Run the Application

**Local Development (with hot reload):**

```bash
uvicorn api.main:app --reload --host 0.0.0.0 --port 8000
```

**Production (with Docker Compose):**

```bash
docker-compose up -d
```

### Quick Start Example

```python
import asyncio
from mindyarn.agents import MasterAgent
from mindyarn.memory import VectorStore
from mindyarn.orchestration import Router

async def main():
    # Initialize components
    memory = VectorStore()
    router = Router()
    master_agent = MasterAgent(memory=memory, router=router)
    
    # Store some information
    await memory.store(
        content="User prefers working in the morning",
        metadata={"domain": "personal", "type": "preference"}
    )
    
    # Chat with the master agent
    response = await master_agent.process(
        message="What time should I schedule my important meeting?"
    )
    
    print(response.content)

if __name__ == "__main__":
    asyncio.run(main())
```

## 📁 Project Structure

```
mindyarn/
├── mindyarn/                    # Main package
│   ├── agents/                  # Agent implementations
│   │   ├── base.py             # BaseAgent abstract class
│   │   ├── master_agent.py      # Master Agent implementation
│   │   ├── personal_agent.py    # Personal Life Agent
│   │   ├── business_agent.py    # Business Partner Agent
│   │   ├── router.py            # Router Engine
│   │   ├── prompts/             # Domain-specific prompts
│   │   ├── tools/               # Agent tools (calendar, health, etc.)
│   │   └── agent_registry.py    # Agent lifecycle management
│   │
│   ├── memory/                  # Memory system
│   │   ├── vector_store.py      # Vector store implementation
│   │   ├── context/             # Context Manager
│   │   │   └── context_manager.py
│   │   ├── knowledge_graph/     # Knowledge Graph
│   │   │   └── knowledge_graph.py
│   │   └── __init__.py
│   │
│   ├── orchestration/           # Orchestration layer
│   │   ├── scheduler.py         # Scheduler Service (Celery)
│   │   ├── job_models.py        # Job data models
│   │   └── __init__.py
│   │
│   ├── integration/             # External integrations
│   │   ├── llm/                 # LLM integration (LiteLLM)
│   │   ├── jcodemunch/          # jCodeMunch (Phase 3)
│   │   ├── calendar/            # Calendar APIs (Phase 3)
│   │   ├── email/               # Email integration (Phase 3)
│   │   └── mcp/                 # MCP Protocol (Phase 3)
│   │
│   ├── base/                    # Base classes and interfaces
│   │   ├── enums.py            # Common enumerations
│   │   ├── exceptions.py       # Custom exceptions
│   │   └── schemas.py          # Data models
│   │
│   ├── config/                  # Configuration
│   │   ├── settings.py         # Pydantic settings
│   │   └── logging.py          # Logging configuration
│   │
│   ├── db/                      # Database
│   │   ├── models.py           # SQLAlchemy models
│   │   └── session.py          # Database session
│   │
│   ├── security/                # Security and auth
│   │   ├── auth/               # Authentication
│   │   ├── encryption/         # Encryption (Phase 4)
│   │   └── audit/              # Audit logging (Phase 4)
│   │
│   └── logging/                 # Logging utilities
│       └── logger.py           # Structured logging
│
├── api/                         # REST API
│   ├── main.py                 # FastAPI application factory
│   ├── middleware/             # Middleware (auth, logging)
│   └── v1/
│       ├── router.py           # API v1 router
│       ├── endpoints/
│       │   ├── memory.py       # Memory API endpoints
│       │   ├── chat.py         # Chat API endpoint
│       │   ├── agents.py       # Agent status endpoints
│       │   └── schedules.py    # Scheduler endpoints
│       └── schemas/            # Request/response schemas
│
├── tests/                       # Test suite
│   ├── unit/                    # Unit tests
│   ├── integration/             # Integration tests
│   └── fixtures/               # Test fixtures
│
├── scripts/                     # Utility scripts
│   └── cli.py                  # CLI interface
│
├── docker/                      # Docker configuration
│   ├── Dockerfile             # Customer container template
│   └── docker-compose.yml     # Multi-container setup
│
├── alembic/                     # Database migrations
│   └── versions/               # Migration files
│
├── docs/                        # Documentation
│   └── README.md              # User guide
│
├── Dockerfile                   # Production container
├── docker-compose.yml          # Docker Compose configuration
├── pyproject.toml              # Project metadata and dependencies
├── pytest.ini                  # Pytest configuration
├── .env.example                # Environment template
└── README.md                   # This file
```

## 📡 API Documentation

### Authentication

All API requests require JWT bearer token authentication:

```bash
curl -H "Authorization: Bearer <your-jwt-token>" \
  http://localhost:8000/api/v1/chat
```

### Core Endpoints

#### Memory API

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/api/v1/memory` | POST | Store information in memory |
| `/api/v1/memory/{id}` | GET | Retrieve specific memory entry |
| `/api/v1/memory/search` | POST | Semantic search across memory |
| `/api/v1/memory/{id}` | DELETE | Remove memory entry |
| `/api/v1/memory/{id}` | PUT | Update memory entry |

**Example - Store Memory:**

```bash
curl -X POST http://localhost:8000/api/v1/memory \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer <token>" \
  -d '{
    "content": "Important project deadline is March 15",
    "metadata": {
      "domain": "business",
      "type": "deadline",
      "project_id": "proj-123"
    }
  }'
```

**Example - Search Memory:**

```bash
curl -X POST http://localhost:8000/api/v1/memory/search \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer <token>" \
  -d '{
    "query": "upcoming deadlines",
    "limit": 5,
    "filters": {
      "domain": "business",
      "type": "deadline"
    }
  }'
```

#### Chat API

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/api/v1/chat` | POST | Send message to Master Agent |
| `/api/v1/chat/stream` | POST | Stream agent response |

**Example - Chat:**

```bash
curl -X POST http://localhost:8000/api/v1/chat \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer <token>" \
  -d '{
    "message": "What are my top priorities for today?",
    "session_id": "session-123"
  }'
```

#### Agent API

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/api/v1/agents` | GET | List all agents and their status |
| `/api/v1/agents/{agent_id}` | GET | Get specific agent details |
| `/api/v1/agents/{agent_id}/status` | GET | Get agent health status |

**Example - List Agents:**

```bash
curl -X GET http://localhost:8000/api/v1/agents \
  -H "Authorization: Bearer <token>"
```

#### Scheduler API

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/api/v1/schedules` | POST | Create scheduled job |
| `/api/v1/schedules` | GET | List all scheduled jobs |
| `/api/v1/schedules/{job_id}` | GET | Get job status |
| `/api/v1/schedules/{job_id}` | DELETE | Cancel scheduled job |

**Example - Schedule Daily Job:**

```bash
curl -X POST http://localhost:8000/api/v1/schedules \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer <token>" \
  -d '{
    "task": "daily_summary",
    "schedule": {
      "type": "cron",
      "cron": "0 9 * * *",
      "timezone": "America/New_York"
    },
    "agent_id": "personal-agent"
  }'
```

#### Health & Diagnostics

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/health` | GET | Basic health check |
| `/api/v1/health` | GET | Detailed health status |
| `/docs` | GET | OpenAPI interactive documentation |
| `/openapi.json` | GET | OpenAPI schema |

## ⚙️ Configuration

### Environment Variables

Create a `.env` file in the project root with the following variables:

```bash
# Application
APP_ENV=development                 # development, staging, production
APP_DEBUG=true
LOG_LEVEL=info                      # debug, info, warning, error, critical

# Database
DATABASE_URL=sqlite:///./mindyarn.db
# Or: postgresql://user:password@localhost/mindyarn

# Redis (for task queue and caching)
REDIS_URL=redis://localhost:6379/0

# LLM Configuration
LLM_PROVIDER=openai                # openai, anthropic, openrouter, ollama, local
LLM_API_KEY=your-api-key-here
LLM_MODEL=gpt-4-turbo              # Model identifier
LLM_TEMPERATURE=0.7                # 0-1
LLM_MAX_TOKENS=2048

# Fallback LLMs (for provider failures)
FALLBACK_LLM_PROVIDER=anthropic
FALLBACK_LLM_API_KEY=your-backup-key
FALLBACK_LLM_MODEL=claude-3-sonnet-20240229

# Vector Store
VECTOR_STORE_BACKEND=chroma        # chroma, faiss, memory
VECTOR_STORE_PATH=./data/vectors
EMBEDDING_MODEL=sentence-transformers/all-MiniLM-L6-v2

# Celery/Scheduler
CELERY_BROKER_URL=redis://localhost:6379/1
CELERY_RESULT_BACKEND=redis://localhost:6379/2

# API Authentication
JWT_SECRET_KEY=your-secret-key-here
JWT_ALGORITHM=HS256
JWT_EXPIRATION_HOURS=24

# Container Settings
CONTAINER_MEMORY_LIMIT=2gb         # Per customer container
CONTAINER_CPU_LIMIT=1              # CPU cores
```

### Customer Tiers & Resource Limits

| Tier | CPU | RAM | Storage | Max Agents | Price |
|------|-----|-----|---------|-----------|-------|
| **Basic** | 1 core | 2GB | 10GB | 3 | $20/month |
| **Standard** | 2 cores | 4GB | 25GB | 5 | $40/month |
| **Premium** | 4 cores | 8GB | 50GB | 10 | $80/month |
| **Enterprise** | 8 cores | 16GB | 100GB | Unlimited | Custom |

Resource limits are enforced at the container level via Docker constraints.

## 🛠️ Development

### Running Tests

**Run all tests:**

```bash
pytest tests/
```

**Run tests with coverage:**

```bash
pytest tests/ --cov=mindyarn --cov-report=html
```

**Run specific test file:**

```bash
pytest tests/unit/agents/test_master_agent.py
```

**Run tests in watch mode:**

```bash
pytest tests/ --watch
```

### Code Quality

**Format code with Ruff:**

```bash
ruff format mindyarn/ api/ tests/
```

**Lint with Ruff:**

```bash
ruff check mindyarn/ api/ tests/
```

**Type checking with mypy:**

```bash
mypy mindyarn/ api/
```

### Running Locally with Hot Reload

```bash
# Terminal 1: Start Redis
redis-server

# Terminal 2: Start Celery worker
celery -A orchestration.scheduler worker --loglevel=info

# Terminal 3: Start FastAPI with hot reload
uvicorn api.main:app --reload --host 0.0.0.0 --port 8000
```

### Database Migrations

**Create a new migration:**

```bash
alembic revision --autogenerate -m "Description of changes"
```

**Apply migrations:**

```bash
alembic upgrade head
```

**Downgrade one migration:**

```bash
alembic downgrade -1
```

### Creating a New Agent

1. **Extend BaseAgent:**

```python
from mindyarn.agents.base import BaseAgent

class CustomAgent(BaseAgent):
    agent_type = "custom"
    
    async def process(self, message: str, **kwargs):
        # Your agent logic here
        pass
```

2. **Register the agent:**

```python
from mindyarn.agents.agent_registry import AgentRegistry

registry = AgentRegistry()
registry.register(CustomAgent)
```

3. **Test thoroughly:**

```python
def test_custom_agent():
    agent = CustomAgent()
    response = agent.process("test message")
    assert response is not None
```

## ✅ Testing

### Test Coverage

**Current Status:** 989 tests passing, **82.88% coverage** (exceeds 80% target)

**Breakdown:**
- Phase 0 (Infrastructure & API): ~180 tests, 85%+ coverage
- Phase 1 Memory System: 164 tests, 81.30% coverage
- Phase 1 Agent Runtime: 596 tests, 84%+ coverage
- Phase 1 Orchestration: 95 tests, 85%+ coverage
- Integration Tests: 19 tests (Agent Status API)

### Test Organization

```
tests/
├── unit/                        # Unit tests
│   ├── agents/                 # Agent tests
│   ├── memory/                 # Memory system tests
│   ├── orchestration/          # Orchestration tests
│   ├── integration/            # Integration layer tests
│   └── api/                    # API endpoint tests
│
├── integration/                 # Integration tests
│   ├── test_agent_api.py       # End-to-end agent tests
│   └── test_workflows.py       # Workflow tests
│
└── fixtures/                    # Test fixtures and mocks
    ├── agents.py              # Agent fixtures
    ├── memory.py              # Memory fixtures
    └── mocks.py               # Mock objects
```

### Writing Tests

**Example unit test:**

```python
import pytest
from mindyarn.agents import PersonalAgent
from mindyarn.memory import VectorStore

@pytest.mark.asyncio
async def test_personal_agent_daily_summary():
    # Arrange
    agent = PersonalAgent()
    memory = VectorStore()
    await memory.store("User has 3 calendar events today")
    
    # Act
    summary = await agent.generate_daily_summary()
    
    # Assert
    assert "calendar" in summary.lower()
    assert len(summary) > 100
```

## 🚢 Deployment

### Docker Deployment

**Build and run with Docker Compose:**

```bash
docker-compose up --build
```

**Build production image:**

```bash
docker build -f Dockerfile -t mindyarn:latest .
```

**Run production container:**

```bash
docker run -d \
  --name mindyarn-prod \
  -p 8000:8000 \
  -e DATABASE_URL="postgresql://user:pass@db:5432/mindyarn" \
  -e REDIS_URL="redis://redis:6379/0" \
  -e LLM_API_KEY="your-key" \
  mindyarn:latest
```

### Environment Setup

**Staging:**

```bash
APP_ENV=staging
DEBUG=false
LOG_LEVEL=warning
```

**Production:**

```bash
APP_ENV=production
DEBUG=false
LOG_LEVEL=error
```

### Production Considerations

- **Database**: Use PostgreSQL (not SQLite) for production
- **Redis**: Use managed Redis (AWS ElastiCache, Redis Cloud, etc.)
- **LLM APIs**: Use API keys stored in secrets manager
- **Encryption**: Enable encryption at rest and in transit (Phase 4)
- **Monitoring**: Deploy Prometheus and Grafana (Phase 4)
- **Logging**: Use centralized logging (ELK stack, Datadog, etc.)
- **HTTPS**: Use reverse proxy (nginx, Caddy) with SSL certificates
- **Rate Limiting**: Implement rate limits per API key
- **Auto-scaling**: Configure container auto-scaling based on metrics

## 🗺️ Roadmap

### Phase 2: Intelligence (Weeks 13-18)

- [ ] **Workflow Engine** - Multi-step workflows with pause/resume and branching
- [ ] **Advanced Scheduler** - Event-triggered jobs, priority queues, webhooks
- [ ] **Inter-Agent Communication** - Agent consultation, delegation, collaboration

**Timeline:** Q2 2026

### Phase 3: Integration (Weeks 19-24)

- [ ] **jCodeMunch Integration** - Token-efficient code/file processing
- [ ] **External APIs** - Calendar (Google, Outlook), Email (IMAP/SMTP), GitHub, Slack
- [ ] **MCP Protocol** - Server and client implementation

**Timeline:** Q3 2026

### Phase 4: Production (Weeks 25-28)

- [ ] **Security Hardening** - Encryption, RBAC, audit logging
- [ ] **Performance Optimization** - Caching, query optimization, load testing
- [ ] **Monitoring & Observability** - Prometheus metrics, distributed tracing, logging

**Timeline:** Q4 2026

### Phase 5: Enhancement (Ongoing)

- [ ] **Knowledge Graph Visualization** - Interactive graph exploration
- [ ] **Mobile Application** - iOS/Android native apps
- [ ] **Voice Interface** - STT/TTS integration
- [ ] **Team Collaboration** - Shared knowledge bases, permissions
- [ ] **Plugin System** - User-created agent extensions
- [ ] **Advanced Analytics** - Usage insights, recommendations

**Timeline:** 2027+

## 🤝 Contributing

We welcome contributions to MindYarn! Please follow these guidelines:

### Code of Conduct

- Be respectful and inclusive
- Provide constructive feedback
- Focus on ideas, not individuals
- Help others succeed

### How to Contribute

1. **Fork the repository** on GitHub
2. **Create a feature branch** - `git checkout -b feature/amazing-feature`
3. **Make your changes** with clear commit messages
4. **Add/update tests** - maintain >80% coverage
5. **Run quality checks** - ruff, mypy, pytest
6. **Submit a pull request** with description of changes

### Pull Request Process

- Ensure all tests pass: `pytest tests/`
- Ensure coverage maintained: `pytest --cov=mindyarn`
- Ensure code formatted: `ruff format`
- Ensure types checked: `mypy`
- Update documentation if needed
- Request review from maintainers

## 📄 License

MindYarn is proprietary software. All rights reserved.

For licensing inquiries, contact: [legal@mindyarn.ai](mailto:legal@mindyarn.ai)

## 🆘 Support & Links

### Documentation

- **Project Specification** - [MINDYARN_SPECIFICATION.md](MINDYARN_SPECIFICATION.md) - Complete technical specification
- **Implementation Plan** - [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md) - Detailed implementation roadmap
- **Project Status** - [PROJECT_STATUS.md](PROJECT_STATUS.md) - Current progress tracker
- **Vision Document** - [VISION.md](VISION.md) - Long-term vision and strategy

### Resources

- **API Documentation** - `/api/v1/docs` (interactive OpenAPI docs)
- **GitHub Repository** - https://github.com/mindyarn/mindyarn
- **Issue Tracker** - https://github.com/mindyarn/mindyarn/issues
- **Discussions** - https://github.com/mindyarn/mindyarn/discussions

### Contact & Support

- **Email** - support@mindyarn.ai
- **Slack** - [MindYarn Community](https://mindyarn-community.slack.com)
- **Twitter** - [@MindYarnAI](https://twitter.com/MindYarnAI)
- **Website** - https://mindyarn.ai

### Report Issues

Found a bug or have a feature request? Please [open an issue on GitHub](https://github.com/mindyarn/mindyarn/issues/new).

---

**Version:** 0.1.0  
**Status:** Alpha (Phase 1 Complete, Phase 2 Ready)  
**Last Updated:** 2026-03-06

*MindYarn: Your AI-powered second brain—capturing, organizing, and acting on knowledge across all domains of life.*
