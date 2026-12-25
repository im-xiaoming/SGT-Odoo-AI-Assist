import asyncio
import os
import sys
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from pathlib import Path
from typing import Literal
from uuid import uuid4

import aiosqlite
import config as settings  # not "config": LangGraph passes a RunnableConfig argument named config
import report_schedule
from prompt import SYSTEM

from langchain_core.messages import trim_messages
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_ollama import ChatOllama
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.config import get_store
from langgraph.graph import START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition
from langgraph.runtime import Runtime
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


def _odoo_uid(config):
    """Odoo user id of the person chatting (the Odoo chat sends it); the API user from the CLI."""
    uid = config["configurable"].get("user_id", "")
    return int(uid) if str(uid).isdigit() else report_schedule.odoo_client.UID


# Vietnamese weekday names -> mon..sun; the model mis-maps "thứ năm" (Thursday) to fri when it translates itself.
DAY_WORDS = {"today": "today", "tomorrow": "tomorrow", "hôm nay": "today", "ngày mai": "tomorrow",
             "thứ hai": "mon", "thứ ba": "tue", "thứ tư": "wed", "thứ năm": "thu", "thứ sáu": "fri", "thứ bảy": "sat",
             "chủ nhật": "sun", "mon": "mon", "tue": "tue", "wed": "wed", "thu": "thu", "fri": "fri", "sat": "sat",
             "sun": "sun"}


@tool
def current_datetime(timezone: str | None = None) -> dict:
    """Current date and time. Use it for any question about now, today, this week/month, or to work
    out dates like "tomorrow 8:00" before scheduling. Take dates from next_7_days; never compute them.

    Args:
        timezone: IANA name like "Asia/Ho_Chi_Minh" or "Europe/London". Omit for local time.
    """
    try:
        now = datetime.now(ZoneInfo(timezone)) if timezone else datetime.now().astimezone()
    except Exception:
        return {"error": f"Unknown timezone {timezone!r}; use an IANA name like Asia/Ho_Chi_Minh"}
    return {"datetime": f"{now:%Y-%m-%d %H:%M:%S}", "weekday": f"{now:%A}", "utc_offset": f"{now:%z}",
            "iso_week": now.isocalendar().week,
            # small models get weekday arithmetic wrong; give them dates to look up instead
            "next_7_days": {f"{d:%A}": f"{d:%Y-%m-%d}" for d in (now + timedelta(days=i) for i in range(1, 8))}}


@tool
async def list_report_schedules() -> dict:
    """List the scheduled lead reports (automatic report notifications) and when each is sent next.

    Returns:
        dict with schedules: list of {id, name, report_covers, repeat, start, next_send, last_sent,
            timezone, end_repeat, recipients, team, active, sections, note, top_n}; custom repeats also
            have every, unit, weekdays.
            Times are local, in the schedule's timezone.
    """
    return await asyncio.to_thread(report_schedule.list_schedules)


@tool
async def set_report_schedule(config: RunnableConfig,
                              report_id: int | None = None,
                              name: str | None = None,
                              report_covers: Literal["day", "week", "month", "quarter", "year"] | None = None,
                              repeat: Literal["never", "daily", "weekdays", "weekends", "weekly", "biweekly",
                                              "monthly", "quarterly", "halfyearly", "yearly", "custom"] | None = None,
                              start_day: Literal[tuple(DAY_WORDS)] | None = None,
                              start_time: str | None = None,
                              start_date: str | None = None,
                              start_in_minutes: int | None = None,
                              every: int | None = None,
                              unit: Literal["minutes", "hours", "days", "weeks", "months", "years"] | None = None,
                              weekdays: list[Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"]] | None = None,
                              end_repeat: str | None = None,
                              recipients: list[str] | None = None,
                              team: str | None = None,
                              active: bool | None = None,
                              sections: list[Literal["summary", "trend", "sellers", "sources", "teams", "deals",
                                                     "lost", "pipeline", "ai", "assessment"]] | None = None,
                              note: str | None = None,
                              top_n: int | None = None) -> dict:
    """Create or change a scheduled lead report: when it is sent, to whom, and what it contains.

    Updates the report given by report_id (or whose name matches exactly), otherwise creates a new one.
    Only the arguments you pass change. A new report needs only start_day/start_time: do not ask for name, sections,
    recipients or team (defaults: all sections, all teams, the person asking). If the user gave no
    frequency, use repeat="never" (send once). Create it, then tell the user what you set. Before changing an existing report, call list_report_schedules
    to get its id. Repeat back what you saved, including next_send.

    Args:
        report_id: Id of the report to change. Omit to create (or to match by exact name).
        name: Report name, e.g. "Weekly sales report".
        report_covers: Data in each report: the last full day, week, month, quarter or year before sending.
        repeat: How often to send. "custom" uses every + unit (+ weekdays).
        start_day: Day of the first send, copied as the user said it ("thứ năm", "ngày mai", "mon"...).
            Never translate or compute a date yourself.
        start_time: Time of the first send, "HH:MM" 24h local. A bare "1:20" in the afternoon is "13:20".
            Repeats keep this time of day (and weekday).
        start_in_minutes: For "in N minutes" / "N phút nữa" (or hours * 60): first send that many minutes from
            now. Use instead of start_day/start_time.
        start_date: "YYYY-MM-DD", only when the user said an exact calendar date; otherwise use start_day.
        every: For custom repeat: every N units.
        unit: For custom repeat: minutes, hours, days, weeks, months or years. "every 1 minute" =
            repeat="custom", every=1, unit="minutes" (reports are checked once a minute, so 1 minute is the minimum).
        weekdays: Days of the week to send, e.g. ["mon"] for "every Monday" or ["tue", "fri"]. ALWAYS pass it
            when the user names a weekday (repeat alone sends on start's weekday). Sets repeat to custom.
        end_repeat: Last day to send, "YYYY-MM-DD". Omit to repeat forever.
        recipients: Who gets it. "me" = the person asking (for "cho tôi", "cho mình" pass ["me"]). Other names only exactly as the user typed
            them for this purpose, never names from memory. Omit for a new report to send to the person asking.
        team: Sales team name to limit the report to; "" for all teams.
        active: False to pause the report, True to resume it.
        sections: The complete list of sections to show; others are hidden. Take the current list from
            list_report_schedules and add or remove what the user asks. summary = KPIs vs previous period,
            trend = leads over time and funnel, sellers / sources / teams = breakdown tables,
            deals = biggest won and lost deals, lost = lost reasons, pipeline = open pipeline and
            revenue forecast, ai = AI-picked leads to prioritize, assessment = automatic comments.
        note: Your own text shown at the top of every report; "" removes it.
        top_n: Rows in the biggest deals and AI picks lists (1-50).

    Returns:
        dict: saved (the schedule after the change, with next_send), or error (and candidates for
            an ambiguous name).
    """
    args = {k: v for k, v in locals().items() if k not in ("config", "start_day", "start_time", "start_date",
                                                          "start_in_minutes")}
    if start_in_minutes is not None:
        if start_in_minutes < 1:
            return {"error": "start_in_minutes must be at least 1"}
        args["start"] = f"{datetime.now() + timedelta(minutes=start_in_minutes):%Y-%m-%d %H:%M}"
    elif start_time or start_day or start_date:
        if not start_time:
            return {"error": "give start_time 'HH:MM' together with start_day or start_date"}
        start_day = DAY_WORDS.get(start_day)
        day = start_date or {"today": None, "tomorrow": None}.get(start_day, start_day)
        if start_day == "tomorrow":
            day = f"{datetime.now() + timedelta(days=1):%Y-%m-%d}"
        args["start"] = f"{day} {start_time}" if day else start_time
    return await asyncio.to_thread(report_schedule.set_schedule, _odoo_uid(config), **args)


@tool
async def delete_report_schedule(report_id: int, confirm: bool = False) -> dict:
    """Delete a scheduled lead report for good. Only when the user explicitly asks to delete or remove one. To only stop it for a while, use
    set_report_schedule with active=False instead.

    First call without confirm, show the user what will be deleted and ask; call again with
    confirm=True only after the user clearly says yes in this conversation.

    Args:
        report_id: Id from list_report_schedules.
        confirm: True only after the user agreed to delete it.

    Returns:
        dict: needs_confirmation (the schedule) and message, or deleted (its name), or error.
    """
    return await asyncio.to_thread(report_schedule.delete_schedule, report_id, confirm)


def make_llm(opts: dict):
    """Chat model from per-request settings (sent by the Odoo chat); config.py values are the defaults."""
    max_out = opts.get("max_output_tokens") or settings.MAX_OUTPUT_TOKENS
    if opts.get("provider") == "openai":  # any OpenAI-compatible API: OpenAI, Anthropic, Gemini, OpenRouter, Groq...
        return ChatOpenAI(model=opts["model"], base_url=opts.get("base_url") or None, api_key=opts.get("api_key") or "none",
                          temperature=settings.TEMPERATURE, max_tokens=None if max_out < 0 else max_out, timeout=170)
    return ChatOllama(model=opts.get("model") or settings.MODEL, base_url=opts.get("base_url") or settings.OLLAMA_URL,
                      temperature=settings.TEMPERATURE, reasoning=False, num_predict=max_out,
                      num_ctx=opts.get("context_window") or settings.CONTEXT_WINDOW)


async def build_agent():
    client = MultiServerMCPClient({
        "odoo-crm": {"transport": "stdio", "command": sys.executable,
                     "args": [str(Path(__file__).with_name("odoo_mcp_server.py"))],
                     "env": dict(os.environ)},  # stdio passes only a few vars by default; the server needs ODOO_* ones
    })
    tools = await client.get_tools() + [save_memory, list_report_schedules, set_report_schedule,
                                         delete_report_schedule, current_datetime]

    async def call_model(state: MessagesState, config: RunnableConfig, runtime: Runtime[dict]):
        opts = runtime.context or {}
        llm = make_llm(opts).bind_tools(tools)
        # Store: long-term memory shared by every conversation of this user.
        memories = await get_store().asearch(("memories", config["configurable"]["user_id"]))
        # shortcut: server clock/timezone (UTC+7 here) stands in for the user's Odoo tz; use res.users.tz if users span zones.
        system = SYSTEM + f"\nNow (local time): {datetime.now().astimezone():%Y-%m-%d %H:%M (%A), UTC%z}."
        if memories:
            system += "\n\nWhat you know about this user:\n" + "\n".join(f"- {m.value['fact']}" for m in memories)
        recent = trim_messages(state["messages"], strategy="last", token_counter=len,
                               max_tokens=opts.get("max_messages") or settings.MAX_CONTEXT_MESSAGES,
                               start_on="human")
        return {"messages": [await llm.ainvoke([("system", system)] + recent)]}

    # context = per-request model settings (incl. API key); unlike config it is never written to the checkpoint DB.
    graph = StateGraph(MessagesState, context_schema=dict)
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
