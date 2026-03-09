"""
Pytest fixtures and mocks for FsExplorer tests.

Provides mock implementations of the Google GenAI client for unit testing
without making actual API calls.
"""

import sys
import os

# ensure the package source is on sys.path for imports
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))


# The Google GenAI SDK is used in production, but for tests we can mock it.
# If the package isn't installed (e.g. in minimal dev env) we define
# placeholder classes to keep imports from failing.
try:
    from google.genai.types import (
        HttpOptions,
        Content,
        GenerateContentResponse,
        Candidate,
        Part,
        GenerateContentResponseUsageMetadata,
    )
except ImportError:  # pragma: no cover - only occurs in test env without sdk
    class HttpOptions:
        pass
    class Content:
        def __init__(self, **kwargs):
            pass
        @classmethod
        def from_text(cls, text=""):
            return cls()
    class GenerateContentResponse:
        def __init__(self, **kwargs):
            pass
    class Candidate:
        def __init__(self, **kwargs):
            pass
    class Part:
        @classmethod
        def from_text(cls, text=""):
            return cls()
    class GenerateContentResponseUsageMetadata:
        def __init__(self, **kwargs):
            pass

# StopAction/Action types are only required to build our dummy responses.  Import
# the real models if possible, but avoid pulling in the full package (which
# brings in httpx) in lightweight test environments.
try:
    from fs_explorer.models import StopAction, Action
except Exception:  # pragma: no cover
    class StopAction:
        def __init__(self, final_result=""):
            self.final_result = final_result
        def model_dump_json(self):
            import json
            return json.dumps({"final_result": self.final_result})
    class Action:
        def __init__(self, action=None, reason=""):
            self.action = action
            self.reason = reason
        def model_dump_json(self):
            import json
            return json.dumps({"action": self.action, "reason": self.reason})


class MockModels:
    """Mock implementation of the GenAI models interface."""
    
    async def generate_content(self, *args, **kwargs) -> GenerateContentResponse:
        """Return a mock response with a stop action."""
        return GenerateContentResponse(
            candidates=[
                Candidate(
                    content=Content(
                        role="model",
                        parts=[
                            Part.from_text(
                                text=Action(
                                    action=StopAction(
                                        final_result="this is a final result"
                                    ),
                                    reason="I am done",
                                ).model_dump_json()
                            )
                        ],
                    )
                )
            ],
            usage_metadata=GenerateContentResponseUsageMetadata(
                prompt_token_count=100,
                candidates_token_count=50,
                total_token_count=150,
            ),
        )


class MockAio:
    """Mock implementation of the async GenAI interface."""
    
    @property
    def models(self) -> MockModels:
        """Return mock models interface."""
        return MockModels()


class MockGenAIClient:
    """
    Mock implementation of the Google GenAI client.
    
    Provides predictable responses for testing without API calls.
    """
    
    def __init__(self, api_key: str, http_options: HttpOptions) -> None:
        """Initialize mock client (ignores parameters)."""
        pass

    @property
    def aio(self) -> MockAio:
        """Return mock async interface."""
        return MockAio()
