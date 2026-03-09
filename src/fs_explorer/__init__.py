"""
FsExplorer - AI-powered filesystem exploration agent.

This package provides an intelligent agent that can explore filesystems,
parse documents, and answer questions about their contents using
Google Gemini for decision-making and Docling for document parsing.

Example usage:
    >>> from fs_explorer import FsExplorerAgent, workflow
    >>> agent = FsExplorerAgent()
    >>> # Use with the workflow for full exploration
    >>> result = await workflow.run(start_event=InputEvent(task="Find the purchase price"))
"""

from .agent import FsExplorerAgent, TokenUsage

# workflows dependency can be missing in lightweight test environments;
# wrap the import in a try/except and provide dummies if needed.
try:
    from .workflow import (
        workflow,
        FsExplorerWorkflow,
        InputEvent,
        ExplorationEndEvent,
        ToolCallEvent,
        GoDeeperEvent,
        AskHumanEvent,
        HumanAnswerEvent,
        get_agent,
        reset_agent,
    )
except ImportError:  # pragma: no cover
    workflow = None
    FsExplorerWorkflow = object
    InputEvent = object
    ExplorationEndEvent = object
    ToolCallEvent = object
    GoDeeperEvent = object
    AskHumanEvent = object
    HumanAnswerEvent = object
    def get_agent():
        class Dummy:
            token_usage = None
            def reset(self):
                pass
        return Dummy()
    def reset_agent():
        pass

from .models import Action, ActionType, Tools

__all__ = [
    # Agent
    "FsExplorerAgent",
    "TokenUsage",
    # Workflow
    "workflow",
    "FsExplorerWorkflow",
    "InputEvent",
    "ExplorationEndEvent",
    "ToolCallEvent",
    "GoDeeperEvent",
    "AskHumanEvent",
    "HumanAnswerEvent",
    "get_agent",
    "reset_agent",
    # Models
    "Action",
    "ActionType",
    "Tools",
]

