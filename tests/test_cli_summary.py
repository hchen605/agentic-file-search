import pytest
from types import SimpleNamespace

from rich.console import Console

from fs_explorer.main import print_workflow_summary


def test_print_workflow_summary_includes_duration(capsys):
    """The CLI summary should include a query time when a duration is passed."""
    # create a dummy agent with minimal token_usage attributes
    usage = SimpleNamespace(
        api_calls=1,
        documents_scanned=2,
        documents_parsed=3,
        prompt_tokens=10,
        completion_tokens=20,
        total_tokens=30,
    )
    agent = SimpleNamespace(token_usage=usage)

    # call the summary printer with duration
    print_workflow_summary(Console(), agent, step_count=5, duration=1.2345)

    captured = capsys.readouterr()
    assert "⏱ Query Time:" in captured.out
    # ensure number formatted correctly
    assert "1.23" in captured.out
