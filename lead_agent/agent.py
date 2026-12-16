import asyncio
import sys
from pathlib import Path
from uuid import uuid4

import aiosqlite
import config as settings  # not "config": LangGraph passes a RunnableConfig argument named config
from prompt import SYSTEM

from langchain_core.messages import trim_messages
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_ollama import ChatOllama
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.config import get_store
from langgraph.graph import START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition
from langgraph.store.sqlite.aio import AsyncSqliteStore



@tool
async def save_memory(fact: str, config: RunnableConfig) -> str:
    """Remember a lasting fact about the user for all future conversations, e.g. their team,
    the region they manage, or how they like answers formatted. Use only for things the user
    says about themselves or their preferences, never for CRM numbers.

    Args:
        fact: One short sentence, e.g. "Manages the Europe team" or "Prefers short answers".

    Returns:
        A confirmation message.
    """
    await get_store().aput(("memories", config["configurable"]["user_id"]), str(uuid4()), {"fact": fact})
    return "Saved."


async def build_agent():
    client = MultiServerMCPClient({
        "odoo-crm": {"transport": "stdio", "command": sys.executable,
                     "args": [str(Path(__file__).with_name("odoo_mcp_server.py"))]},
    })
    tools = await client.get_tools() + [save_memory]
    llm = ChatOllama(model=settings.MODEL, base_url=settings.OLLAMA_URL, temperature=settings.TEMPERATURE,
                     reasoning=False, num_predict=settings.MAX_OUTPUT_TOKENS,
                     num_ctx=settings.CONTEXT_WINDOW).bind_tools(tools)

    async def call_model(state: MessagesState, config: RunnableConfig):
        # Store: long-term memory shared by every conversation of this user.
        memories = await get_store().asearch(("memories", config["configurable"]["user_id"]))
        system = SYSTEM
        if memories:
            system += "\n\nWhat you know about this user:\n" + "\n".join(f"- {m.value['fact']}" for m in memories)
        recent = trim_messages(state["messages"], strategy="last", token_counter=len,
                               max_tokens=settings.MAX_CONTEXT_MESSAGES, start_on="human")
        return {"messages": [await llm.ainvoke([("system", system)] + recent)]}

    graph = StateGraph(MessagesState)
    graph.add_node("model", call_model)
    graph.add_node("tools", ToolNode(tools))
    graph.add_edge(START, "model")
    graph.add_conditional_edges("model", tools_condition)  # tool call -> "tools", otherwise -> END
    graph.add_edge("tools", "model")
    # Checkpointer: per-thread conversation memory. Store: long-term memory per user. Both survive restarts.
    checkpointer = AsyncSqliteSaver(await aiosqlite.connect(settings.CHECKPOINT_DB))
    # The store issues its own BEGIN, so its connection must be in autocommit mode (isolation_level=None).
    store = AsyncSqliteStore(await aiosqlite.connect(settings.STORE_DB, isolation_level=None))
    await checkpointer.setup()
    await store.setup()
    return graph.compile(checkpointer=checkpointer, store=store)


async def close_agent(agent):
    # aiosqlite runs each connection in a thread; unclosed, it keeps the process from exiting.
    await agent.checkpointer.conn.close()
    await agent.store.conn.close()


async def main():
    agent = await build_agent()
    config = {"configurable": {"thread_id": "cli", "user_id": "cli"}}
    while (q := input("\nBạn: ").strip()) not in ("", "exit"):
        # The checkpointer keeps the thread, so only the new question is sent.
        result = await agent.ainvoke({"messages": [("user", q)]}, config)
        print("Agent:", result["messages"][-1].content)
    await close_agent(agent)


if __name__ == "__main__":
    asyncio.run(main())
