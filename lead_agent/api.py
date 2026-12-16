import json
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI
from langchain_core.messages import ToolMessage
from pydantic import BaseModel

from agent import build_agent, close_agent


class Message(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class ChatRequest(BaseModel):
    thread_id: str   # one conversation; its memory lives in the checkpointer
    user_id: str     # owner; long-term memories in the store are per user
    question: str
    # Only used to rebuild a thread missing from the checkpoint DB (e.g. the file was deleted).
    history: list[Message] = []
    
    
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
    result = await agent.ainvoke({"messages": seed + [("user", req.question)]}, config)
    new = result["messages"][seen + len(seed):]  # only what this turn added
    return {"answer": new[-1].content, "charts": _charts(new)}

@app.delete("/threads/{thread_id}")
async def delete_thread(thread_id: str):
    await app.state.agent.checkpointer.adelete_thread(thread_id)
    return {"deleted": thread_id}
