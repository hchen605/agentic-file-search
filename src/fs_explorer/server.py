"""
FastAPI server for FsExplorer web UI.

Provides a WebSocket endpoint for real-time workflow streaming
and serves the single-page HTML interface.
"""

import json
import asyncio
import os
from pathlib import Path
from typing import Any

# fastapi is only required when running the server; tests may not have it
try:
    from fastapi import FastAPI, WebSocket, WebSocketDisconnect
except ImportError:  # pragma: no cover
    # dummy stand-ins for type hints / minimal usage
    class FastAPI:
        def __init__(self, *args, **kwargs):
            pass
        def on_event(self, *args, **kwargs):
            def decorator(fn):
                return fn
            return decorator
        def get(self, *args, **kwargs):
            def decorator(fn):
                return fn
            return decorator
        def websocket(self, *args, **kwargs):
            def decorator(fn):
                return fn
            return decorator
    class WebSocket:
        pass
    class WebSocketDisconnect(Exception):
        pass

# additional imports for logging summary
from datetime import datetime
from rich.console import Console
from .main import print_workflow_summary
# response and staticfiles imports may not be available in test env
try:
    from fastapi.responses import HTMLResponse, FileResponse, JSONResponse
    from fastapi.staticfiles import StaticFiles
except ImportError:  # pragma: no cover
    class HTMLResponse:
        def __init__(self, *args, **kwargs):
            pass
    class FileResponse(HTMLResponse):
        pass
    class JSONResponse(HTMLResponse):
        pass
    class StaticFiles:
        def __init__(self, *args, **kwargs):
            pass

# pydantic BaseModel used only for TaskRequest
try:
    from pydantic import BaseModel
except ImportError:  # pragma: no cover
    class BaseModel:
        def __init__(self, **data):
            for k,v in data.items():
                setattr(self, k, v)

# workflows is a heavy dependency used at runtime; in test environments
# it may not be installed, so we import lazily and provide no-op stand-ins.
try:
    from .workflow import (
        workflow,
        InputEvent,
        ToolCallEvent,
        GoDeeperEvent,
        AskHumanEvent,
        HumanAnswerEvent,
        ExplorationEndEvent,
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
    ExplorationEndEvent = object
    def get_agent():
        class Dummy:
            token_usage = None
            def reset(self):
                pass
        return Dummy()
    def reset_agent():
        pass

# for cache pre-warming
from .fs import _get_cached_or_parse, SUPPORTED_EXTENSIONS
import glob


app = FastAPI(title="FsExplorer", description="AI-powered filesystem exploration")

# Pre-warm cache folder environment variable. If set, when the server
# starts it will parse every supported document under this directory so that
# subsequent queries are faster.
# PREWARM_FOLDER is read on demand inside the handler (not cached)



class TaskRequest(BaseModel):
    """Request model for task submission."""
    task: str
    folder: str = "."


@app.get("/", response_class=HTMLResponse)
async def get_ui():
    """Serve the main UI HTML file."""
    html_path = Path(__file__).parent / "ui.html"
    if html_path.exists():
        return HTMLResponse(content=html_path.read_text(), status_code=200)
    return HTMLResponse(content="<h1>UI not found</h1>", status_code=404)


@app.get("/api/folders")
async def list_folders(path: str = "."):
    """
    List folders in the given path.
    Returns list of folder names and current path info.
    """
    try:
        base_path = Path(path).resolve()
        if not base_path.exists():
            return JSONResponse({"error": "Path not found"}, status_code=404)
        if not base_path.is_dir():
            return JSONResponse({"error": "Not a directory"}, status_code=400)
        
        # Get folders (non-hidden)
        folders = sorted([
            f.name for f in base_path.iterdir()
            if f.is_dir() and not f.name.startswith('.')
        ])
        
        # Get parent path (if not at root)
        parent = str(base_path.parent) if base_path != base_path.parent else None
        
        return {
            "current": str(base_path),
            "parent": parent,
            "folders": folders,
            "files_count": len([f for f in base_path.iterdir() if f.is_file()]),
        }
    except PermissionError:
        return JSONResponse({"error": "Permission denied"}, status_code=403)
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)


@app.websocket("/ws/explore")
async def websocket_explore(websocket: WebSocket):
    """
    WebSocket endpoint for real-time exploration streaming.
    
    Protocol:
    1. Client sends: {"task": "user question"}
    2. Server streams events: {"type": "...", "data": {...}}
    3. Final event: {"type": "complete", "data": {...}}
    """
    await websocket.accept()
    
    try:
        # Receive the task
        data = await websocket.receive_json()
        task = data.get("task", "")
        folder = data.get("folder", ".")
        
        if not task:
            await websocket.send_json({
                "type": "error",
                "data": {"message": "No task provided"}
            })
            return
        
        # Validate folder
        folder_path = Path(folder).resolve()
        if not folder_path.exists() or not folder_path.is_dir():
            await websocket.send_json({
                "type": "error",
                "data": {"message": f"Invalid folder: {folder}"}
            })
            return
        
        # Reset agent state (chat history + token usage) for fresh query.
        # NOTE: We call .reset() on the existing instance rather than
        # reset_agent() because the workflow's Resource(get_agent) caches
        # the agent object.
        get_agent().reset()

        # Send start event
        await websocket.send_json({
            "type": "start",
            "data": {"task": task, "folder": str(folder_path)}
        })

        # Run the workflow — pass the absolute folder path so the
        # workflow uses it directly instead of depending on os.chdir().
        step_number = 0
        # track start time for summary logging
        start_time = datetime.now()
        handler = workflow.run(
            start_event=InputEvent(task=task, folder=str(folder_path))
        )
        
        async for event in handler.stream_events():
            if isinstance(event, ToolCallEvent):
                step_number += 1
                await websocket.send_json({
                    "type": "tool_call",
                    "data": {
                        "step": step_number,
                        "tool_name": event.tool_name,
                        "tool_input": event.tool_input,
                        "reason": event.reason,
                    }
                })
                
            elif isinstance(event, GoDeeperEvent):
                step_number += 1
                await websocket.send_json({
                    "type": "go_deeper",
                    "data": {
                        "step": step_number,
                        "directory": event.directory,
                        "reason": event.reason,
                    }
                })
                
            elif isinstance(event, AskHumanEvent):
                step_number += 1
                await websocket.send_json({
                    "type": "ask_human",
                    "data": {
                        "step": step_number,
                        "question": event.question,
                        "reason": event.reason,
                    }
                })
                
                # Wait for human response
                response_data = await websocket.receive_json()
                if response_data.get("type") == "human_response":
                    handler.ctx.send_event(
                        HumanAnswerEvent(response=response_data.get("response", ""))
                    )
        
        # Get final result
        result = await handler
        
        # compute duration and print summary on server terminal
        end_time = datetime.now()
        duration = (end_time - start_time).total_seconds()
        agent = get_agent()
        try:
            print_workflow_summary(Console(), agent, step_number, duration)
        except Exception:
            pass
        # Get token usage
        usage = agent.token_usage

        await websocket.send_json({
            "type": "complete",
            "data": {
                "final_result": result.final_result,
                "error": result.error,
                "stats": {
                    "steps": step_number,
                    "api_calls": usage.api_calls,
                    "documents_scanned": usage.documents_scanned,
                    "documents_parsed": usage.documents_parsed,
                    "prompt_tokens": usage.prompt_tokens,
                    "completion_tokens": usage.completion_tokens,
                    "total_tokens": usage.total_tokens,
                    "tool_result_chars": usage.tool_result_chars,
                    "estimated_cost": 0.0,  # Local model = free
                    "model": f"{agent._model_name} (Local via Ollama)",
                }
            }
        })
        
    except WebSocketDisconnect:
        pass
    except Exception as e:
        await websocket.send_json({
            "type": "error",
            "data": {"message": str(e)}
        })
    finally:
        pass




@app.on_event("startup")
def prewarm_cache_event() -> None:
    """Startup handler that optionally pre-parses documents.

    The folder to warm is controlled by the PREWARM_FOLDER environment variable.
    It defaults to `data/test_acquisition` when running the demo, but you can
    set it to any directory path.  Nonexistent folders are ignored.
    """
    folder = os.environ.get("PREWARM_FOLDER") or "data/test_acquisition"
    if not folder:
        return
    if not os.path.isdir(folder):
        print(f"[prewarm] folder not found: {folder}")
        return

    print(f"[prewarm] scanning and parsing documents under {folder}...")
    # recursive walk for supported extensions
    count = 0
    for root, dirs, files in os.walk(folder):
        for fname in files:
            ext = os.path.splitext(fname)[1].lower()
            if ext in SUPPORTED_EXTENSIONS:
                path = os.path.join(root, fname)
                try:
                    _get_cached_or_parse(path)
                    count += 1
                except Exception as e:
                    print(f"[prewarm] failed to parse {path}: {e}")
    print(f"[prewarm] completed, parsed {count} files into cache")


def run_server(host: str = "0.0.0.0", port: int = 8000):
    """Run the FastAPI server."""
    import uvicorn
    uvicorn.run(app, host=host, port=port)


if __name__ == "__main__":
    run_server()

