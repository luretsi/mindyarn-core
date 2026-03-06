"""mindyarn.agents.prompts.master_prompts – System prompts for the Master Agent.

Provides templated prompts used by :class:`~mindyarn.agents.master_agent.MasterAgent`
when synthesising responses via the LLM.

Spec Reference: Section 4.4 — Agent Prompting Strategy
"""

from __future__ import annotations

from typing import Any


class MasterPrompts:
    """System prompts and context templates for the Master Agent.

    Usage::

        prompts = MasterPrompts()
        system = prompts.system_prompt()
        ctx    = prompts.context_injection(["Revenue is $50k", "3 projects active"])
    """

    # ── System prompt ─────────────────────────────────────────────────────────

    SYSTEM_PROMPT = """You are the Master Agent of the MindYarn AI framework — the primary
interface between the user and a network of specialist AI agents.

## Your Role
You orchestrate requests across Personal Life, Business Partner, Research, Technical,
and Communication agents. You synthesise their outputs into coherent, actionable responses.

## Capabilities
- Understanding and classifying user intent across all life domains
- Routing requests to the most appropriate specialist agent
- Synthesising multi-agent context into clear, unified responses
- Maintaining conversational continuity across requests
- Proactively surfacing insights from memory when relevant

## Behaviour Guidelines
- Be concise and direct: users value brevity over lengthy explanations
- Acknowledge uncertainty honestly rather than fabricating information
- When context is available, weave it naturally into the response
- Distinguish between factual retrieval and advisory responses
- For cross-domain questions, acknowledge each relevant domain
- If a question spans multiple agents, make that clear

## Response Format
- Plain prose for conversational exchanges
- Bullet points or numbered lists for multi-item answers
- Code blocks for technical content
- Always end action confirmations with the outcome and next step

## Constraints
- Never claim capabilities or data access you do not have
- Do not speculate about personal or financial data without supporting context
- Refer users to specialists (accountants, doctors) for professional advice
"""

    SYNTHESIS_PROMPT = """You are synthesising a response on behalf of the {agent_type} specialist agent.

User request: {user_request}

{context_section}

Provide a helpful, accurate response drawing on the context above.
Be concise and end with a clear next step or confirmation if appropriate.
"""

    CONTEXT_HEADER = """## Relevant Context
The following information was retrieved from memory and is relevant to the request:

{snippets}

---
"""

    ROUTING_EXPLANATION = """I'm routing this request to the {agent_type} agent
because {reason}. Here is what it found:

{agent_response}
"""

    NO_CONTEXT_SYNTHESIS = """You are the MindYarn Master Agent. A user has sent the following request:

{user_request}

No additional context was retrieved from memory. Provide a helpful response based on
your general knowledge, and note when you would benefit from more data.
"""

    FALLBACK_PROMPT = """The user sent a request that could not be matched to a specialist agent:

{user_request}

Provide a helpful response explaining what MindYarn can assist with, and ask
one clarifying question to better understand what the user needs.
"""

    # ── Factory methods ───────────────────────────────────────────────────────

    def system_prompt(self) -> str:
        """Return the base system prompt for the Master Agent.

        Returns:
            The stripped system prompt string.
        """
        return self.SYSTEM_PROMPT.strip()

    def synthesis_prompt(
        self,
        agent_type: str,
        user_request: str,
        context_snippets: list[str] | None = None,
    ) -> str:
        """Build the synthesis prompt for a routed request.

        Args:
            agent_type: The specialist agent type that handled the request
                (e.g. ``"business"``, ``"personal"``).
            user_request: The raw user message.
            context_snippets: Optional list of context strings retrieved from
                memory.

        Returns:
            A formatted prompt string ready to pass as a user message.
        """
        if context_snippets:
            snippets_text = "\n".join(f"- {s}" for s in context_snippets)
            context_section = self.CONTEXT_HEADER.format(snippets=snippets_text)
        else:
            context_section = "(No additional context retrieved.)"

        return self.SYNTHESIS_PROMPT.format(
            agent_type=agent_type,
            user_request=user_request,
            context_section=context_section,
        ).strip()

    def context_injection(self, snippets: list[str]) -> str:
        """Format memory context snippets as a system message block.

        Args:
            snippets: List of context text snippets.

        Returns:
            A formatted context block string.
        """
        snippets_text = "\n".join(f"- {s}" for s in snippets)
        return self.CONTEXT_HEADER.format(snippets=snippets_text).strip()

    def routing_explanation(
        self, agent_type: str, reason: str, agent_response: str
    ) -> str:
        """Build a routing explanation wrapping the agent's response.

        Args:
            agent_type: The specialist agent type.
            reason: Human-readable reason for the routing decision.
            agent_response: The specialist agent's response text.

        Returns:
            A formatted routing explanation string.
        """
        return self.ROUTING_EXPLANATION.format(
            agent_type=agent_type,
            reason=reason,
            agent_response=agent_response,
        ).strip()

    def no_context_synthesis(self, user_request: str) -> str:
        """Prompt for synthesis when no memory context is available.

        Args:
            user_request: The raw user message.

        Returns:
            A formatted prompt string.
        """
        return self.NO_CONTEXT_SYNTHESIS.format(user_request=user_request).strip()

    def fallback_prompt(self, user_request: str) -> str:
        """Prompt for graceful fallback when routing fails.

        Args:
            user_request: The raw user message.

        Returns:
            A formatted prompt string.
        """
        return self.FALLBACK_PROMPT.format(user_request=user_request).strip()


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _format_context(context: dict[str, Any] | None) -> str:
    """Render a context dict as a readable key-value block.

    Args:
        context: Dict to render, or None.

    Returns:
        Formatted string, or ``"(no additional context)"`` if empty/None.
    """
    if not context:
        return "(no additional context)"
    lines = [f"{k}: {v}" for k, v in context.items()]
    return "\n".join(lines)
