"""mindyarn.agents.prompts – Prompt libraries for specialist agents.

Provides:
    - PersonalPrompts: system prompts and templates for the Personal Life Agent
    - BusinessPrompts: system prompts and templates for the Business Partner Agent
"""

from mindyarn.agents.prompts.business_prompts import BusinessPrompts
from mindyarn.agents.prompts.personal_prompts import PersonalPrompts

__all__ = [
    "PersonalPrompts",
    "BusinessPrompts",
]
