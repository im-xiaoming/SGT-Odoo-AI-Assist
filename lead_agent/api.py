import json
from contextlib import asynccontextmanager
from typing import Literal

import httpx
from fastapi import FastAPI, HTTPException
from langchain_core.messages import AIMessage, HumanMessage, RemoveMessage, ToolMessage
from langgraph.graph.message import REMOVE_ALL_MESSAGES
from pydantic import BaseModel

import config as settings
from agent import build_agent, close_agent, make_llm


class Message(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class LLMSettings(BaseModel):
    provider: Literal["ollama", "openai"] = "ollama"
    model: str = ""
    base_url: str = ""
    api_key: str = ""  # only held in memory for this request
    max_output_tokens: int = 0  # 0 = config.py default
    context_window: int = 0     # Ollama only
    max_messages: int = 0


class ChatRequest(BaseModel):
    thread_id: str   # one conversation; its memory lives in the checkpointer
    user_id: str     # owner; long-term memories in the store are per user
    question: str
    # Only used to rebuild a thread missing from the checkpoint DB (e.g. the file was deleted).
    history: list[Message] = []
    llm: LLMSettings = LLMSettings()

    
@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.agent = await build_agent()  # build once at startup, reuse for every request
    yield
    await close_agent(app.state.agent)


app = FastAPI(lifespan=lifespan)


def _charts(messages):
    charts = []
    for m in messages:
        if not isinstance(m, ToolMessage):
            continue
        for block in m.content:
            try:
                data = json.loads(block["text"])
            except (json.JSONDecodeError, KeyError, TypeError):
                continue  # not JSON (e.g. a tool error message): skip
            if isinstance(data, dict) and "chart" in data:
                charts.append(data["chart"])
    return charts


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.post("/chat")
async def chat(req: ChatRequest):
    agent = app.state.agent
    config = {"configurable": {"thread_id": req.thread_id, "user_id": req.user_id}}
    seen = len((await agent.aget_state(config)).values.get("messages", []))
    seed = [] if seen else [(m.role, m.content) for m in req.history]
    result = await agent.ainvoke({"messages": seed + [("user", req.question)]}, config, context=req.llm.model_dump())
    new = result["messages"][seen + len(seed):]  # only what this turn added
    return {"answer": new[-1].content, "charts": _charts(new)}

@app.delete("/threads/{thread_id}")
async def delete_thread(thread_id: str):
    await app.state.agent.checkpointer.adelete_thread(thread_id)
    return {"deleted": thread_id}


def _cfg(thread_id):
    return {"configurable": {"thread_id": thread_id}}


@app.get("/models")
async def models():
    """Models installed in Ollama, for the model picker."""
    try:
        async with httpx.AsyncClient(timeout=5) as c:
            tags = (await c.get(f"{settings.OLLAMA_URL}/api/tags")).json()["models"]
    except (httpx.HTTPError, KeyError, ValueError):
        return {"ollama": [], "default": settings.MODEL}
    return {"ollama": [m["name"] for m in tags], "default": settings.MODEL}


@app.get("/threads/{thread_id}/context")
async def context(thread_id: str):
    """How full the conversation is: messages kept, and tokens the model read on its last call."""
    msgs = (await app.state.agent.aget_state(_cfg(thread_id))).values.get("messages", [])
    usage = next((m.usage_metadata for m in reversed(msgs) if isinstance(m, AIMessage) and m.usage_metadata), None)
    return {"messages": len(msgs), "tokens": (usage or {}).get("input_tokens", 0)}


class CompactRequest(BaseModel):
    llm: LLMSettings = LLMSettings()
    history: list[Message] = []  # used when the agent no longer has the thread


@app.post("/threads/{thread_id}/compact")
async def compact(thread_id: str, req: CompactRequest):
    """Replace the conversation with a short summary, so long chats fit the model again."""
    agent = app.state.agent
    msgs = (await agent.aget_state(_cfg(thread_id))).values.get("messages", [])
    text = "\n".join(f"{m.type}: {m.content}" for m in msgs if m.content and not isinstance(m, ToolMessage)) \
        or "\n".join(f"{m.role}: {m.content}" for m in req.history)
    if not text:
        raise HTTPException(400, "Nothing to summarize")
    llm = make_llm(req.llm.model_dump())
    summary = (await llm.ainvoke([
        ("system", "Summarize this conversation between a sales manager and a CRM assistant in the language it "
                   "uses. Keep every number, name, filter, decision and open question. Max 200 words."),
        ("user", text[-60000:])])).content  # shortcut: drops the oldest text beyond 60k chars; fine for chat sizes
    await agent.aupdate_state(_cfg(thread_id), {"messages": [
        RemoveMessage(id=REMOVE_ALL_MESSAGES),
        HumanMessage(f"Summary of our earlier conversation:\n{summary}"), AIMessage("OK.")]}, as_node="model")
    return {"summary": summary}
