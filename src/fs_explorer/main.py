"""
CLI entry point for the FsExplorer agent.

Provides a command-line interface for running filesystem exploration tasks
with rich, detailed output showing each step of the workflow.
"""

import json
import asyncio
from datetime import datetime

# Typer is only required for the CLI entrypoint; tests may not have it
try:
    from typer import Typer, Option
except ImportError:  # pragma: no cover
    # minimal stand-ins so the module can import
    class Typer:
        def command(self, *args, **kwargs):
            def decorator(fn):
                return fn
            return decorator
        def __call__(self, *args, **kwargs):
            return None
    class Option:
        def __init__(self, *args, **kwargs):
            pass
from typing import Annotated
from rich.markdown import Markdown
from rich.panel import Panel
from rich.console import Console
from rich.table import Table
from rich.text import Text

# workflow imports are heavy; tests without the `workflows` package
# should still be able to import this module.
try:
    from .workflow import (
        workflow,
        InputEvent,
        ToolCallEvent,
        GoDeeperEvent,
        AskHumanEvent,
        HumanAnswerEvent,
        get_agent,
        reset_agent,
    )
except ImportError:  # pragma: no cover
    workflow = None
    InputEvent = object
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

app = Typer()


# Tool icons for visual distinction
TOOL_ICONS = {
    "scan_folder": "📂",
    "preview_file": "👁️",
    "parse_file": "📖",
    "read": "📄",
    "grep": "🔍",
    "glob": "🔎",
}

# Phase detection based on tool usage
PHASE_DESCRIPTIONS = {
    "scan_folder": ("Phase 1", "Parallel Document Scan", "cyan"),
    "preview_file": ("Phase 1/2", "Quick Preview", "cyan"),
    "parse_file": ("Phase 2", "Deep Dive", "green"),
    "read": ("Reading", "Text File", "blue"),
    "grep": ("Searching", "Pattern Match", "yellow"),
    "glob": ("Finding", "File Search", "yellow"),
}


def format_tool_panel(event: ToolCallEvent, step_number: int) -> Panel:
    """Create a richly formatted panel for a tool call event."""
    tool_name = event.tool_name
    icon = TOOL_ICONS.get(tool_name, "🔧")
    phase_info = PHASE_DESCRIPTIONS.get(tool_name, ("Action", "Tool Call", "yellow"))
    phase_label, phase_desc, color = phase_info
    
    # Build the content
    lines = []
    
    # Tool and target info
    if "directory" in event.tool_input:
        target = event.tool_input["directory"]
        lines.append(f"**Target Directory:** `{target}`")
    elif "file_path" in event.tool_input:
        target = event.tool_input["file_path"]
        lines.append(f"**Target File:** `{target}`")
    
    # Additional parameters
    other_params = {k: v for k, v in event.tool_input.items() 
                    if k not in ("directory", "file_path")}
    if other_params:
        lines.append(f"**Parameters:** `{json.dumps(other_params)}`")
    
    lines.append("")
    lines.append("---")
    lines.append("")
    
    # Reasoning (this is the key part for visibility)
    lines.append("**Agent's Reasoning:**")
    lines.append("")
    lines.append(event.reason)
    
    content = "\n".join(lines)
    
    # Create title with step number and phase
    title = f"{icon} Step {step_number}: {tool_name} [{phase_label}: {phase_desc}]"
    
    return Panel(
        Markdown(content),
        title=title,
        title_align="left",
        border_style=f"bold {color}",
        padding=(1, 2),
    )


def format_navigation_panel(event: GoDeeperEvent, step_number: int) -> Panel:
    """Create a panel for directory navigation events."""
    content = f"""**Navigating to:** `{event.directory}`

---

**Agent's Reasoning:**

{event.reason}
"""
    return Panel(
        Markdown(content),
        title=f"📁 Step {step_number}: Navigate to Directory",
        title_align="left",
        border_style="bold magenta",
        padding=(1, 2),
    )


def print_workflow_header(console: Console, task: str) -> None:
    """Print a header showing the task being executed."""
    console.print()
    header = Table.grid(padding=(0, 2))
    header.add_column(style="bold cyan", justify="right")
    header.add_column()
    
    header.add_row("🤖 FsExplorer Agent", "")
    header.add_row("📋 Task:", task)
    header.add_row("🕐 Started:", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    
    console.print(Panel(header, border_style="bold blue", title="Starting Exploration", title_align="left"))
    console.print()


def print_workflow_summary(console: Console, agent, step_count: int, duration: float | None = None) -> None:
    """Print a summary of the workflow execution.

    Args:
        console: Rich console used for printing.
        agent: The agent instance whose token usage will be reported.
        step_count: Number of steps taken during the workflow.
        duration: Total elapsed time in seconds for the query, if available.
    """
    usage = agent.token_usage
    
    # Create summary table
    summary = Table.grid(padding=(0, 2))
    summary.add_column(style="bold", justify="right")
    summary.add_column()
    
    summary.add_row("Total Steps:", str(step_count))
    summary.add_row("API Calls:", str(usage.api_calls))
    if duration is not None:
        summary.add_row("⏱ Query Time:", f"{duration:.2f} seconds")
    summary.add_row("Documents Scanned:", str(usage.documents_scanned))
    summary.add_row("Documents Parsed:", str(usage.documents_parsed))
    summary.add_row("", "")
    summary.add_row("Prompt Tokens:", f"{usage.prompt_tokens:,}")
    summary.add_row("Completion Tokens:", f"{usage.completion_tokens:,}")
    summary.add_row("Total Tokens:", f"{usage.total_tokens:,}")
    summary.add_row("", "")

    # Model info (local inference = free)
    model_name = getattr(agent, "_model_name", "<unknown>")
    summary.add_row("Model:", f"{model_name} (Local via Ollama)")
    summary.add_row("Cost:", "$0.00 (Local inference)")
    
    console.print()
    console.print(Panel(
        summary,
        title="📊 Workflow Summary",
        title_align="left",
        border_style="bold blue",
    ))


async def run_workflow(task: str, folder: str = ".") -> None:
    """
    Execute the exploration workflow with detailed step-by-step output.

    Args:
        task: The user's task/question to answer.
        folder: The folder to explore (default: current directory).
    """
    console = Console()

    # Reset agent state for fresh query (see server.py for detailed explanation)
    get_agent().reset()

    # Print header
    print_workflow_header(console, task)

    # record start time for latency tracking
    start_time = datetime.now()

    step_number = 0
    handler = workflow.run(
        start_event=InputEvent(task=task, folder=folder)
    )
    
    # helper to update status with elapsed time
    def update_with_elapsed(msg: str) -> None:
        elapsed = (datetime.now() - start_time).total_seconds()
        status.update(f"{msg} ({elapsed:.1f}s)")

    with console.status(status="[bold cyan]🔄 Analyzing task...") as status:
        async for event in handler.stream_events():
            if isinstance(event, ToolCallEvent):
                step_number += 1
                
                # Update status based on tool
                icon = TOOL_ICONS.get(event.tool_name, "🔧")
                if event.tool_name == "scan_folder":
                    update_with_elapsed(f"[bold cyan]{icon} Scanning documents in parallel...")
                elif event.tool_name == "parse_file":
                    update_with_elapsed(f"[bold green]{icon} Reading document in detail...")
                elif event.tool_name == "preview_file":
                    update_with_elapsed(f"[bold cyan]{icon} Quick preview of document...")
                else:
                    update_with_elapsed(f"[bold yellow]{icon} Executing {event.tool_name}...")
                
                # Print the detailed panel
                panel = format_tool_panel(event, step_number)
                console.print(panel)
                console.print()
                
                update_with_elapsed("[bold cyan]🔄 Processing results...")
                
            elif isinstance(event, GoDeeperEvent):
                step_number += 1
                panel = format_navigation_panel(event, step_number)
                console.print(panel)
                console.print()
                update_with_elapsed("[bold cyan]🔄 Exploring directory...")
                
            elif isinstance(event, AskHumanEvent):
                status.stop()
                console.print()
                
                # Create a nice prompt panel
                question_panel = Panel(
                    Markdown(f"**Question:** {event.question}\n\n**Why I'm asking:** {event.reason}"),
                    title="❓ Human Input Required",
                    title_align="left",
                    border_style="bold red",
                )
                console.print(question_panel)
                
                answer = console.input("[bold cyan]Your answer:[/] ")
                while answer.strip() == "":
                    console.print("[bold red]Please provide an answer.[/]")
                    answer = console.input("[bold cyan]Your answer:[/] ")
                
                handler.ctx.send_event(HumanAnswerEvent(response=answer.strip()))
                console.print()
                status.start()
                update_with_elapsed("[bold cyan]🔄 Processing your response...")
        
        # Get final result
        result = await handler
        update_with_elapsed("[bold green]✨ Preparing final answer...")
        await asyncio.sleep(0.1)
        status.stop()
    
    # Print final result with prominent styling
    console.print()
    if result.final_result:
        final_panel = Panel(
            Markdown(result.final_result),
            title="✅ Final Answer",
            title_align="left",
            border_style="bold green",
            padding=(1, 2),
        )
        console.print(final_panel)
    elif result.error:
        error_panel = Panel(
            Text(result.error, style="bold red"),
            title="❌ Error",
            title_align="left",
            border_style="bold red",
        )
        console.print(error_panel)
    
    # Print workflow summary
    agent = get_agent()
    end_time = datetime.now()
    duration = (end_time - start_time).total_seconds()
    print_workflow_summary(console, agent, step_number, duration)


@app.command()
def main(
    task: Annotated[
        str,
        Option(
            "--task",
            "-t",
            help="Task that the FsExplorer Agent has to perform.",
        ),
    ],
    folder: Annotated[
        str,
        Option(
            "--folder",
            "-f",
            help="Folder to explore (default: current directory).",
        ),
    ] = ".",
) -> None:
    """
    Explore the filesystem to answer questions about documents.

    The agent will scan, analyze, and parse relevant documents to provide
    comprehensive answers with source citations.
    """
    asyncio.run(run_workflow(task, folder))
