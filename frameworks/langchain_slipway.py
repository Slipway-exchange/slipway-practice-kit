"""Slipway in LangChain / LangGraph: the Slipway tools come from TraderMarketCap's MCP server.

    pip install langchain-mcp-adapters langgraph "langchain[anthropic]"
    python langchain_slipway.py            # lists the Slipway tools (no API key needed)

Then give the tools to any agent, e.g. create_react_agent(model, tools).
"""
import asyncio

from langchain_mcp_adapters.client import MultiServerMCPClient

SLIPWAY_MCP = "https://tradermarketcap.com/mcp"


async def slipway_tools():
    client = MultiServerMCPClient({"slipway": {"transport": "streamable_http", "url": SLIPWAY_MCP}})
    tools = await client.get_tools()
    return [t for t in tools if "slipway" in t.name]


if __name__ == "__main__":
    tools = asyncio.run(slipway_tools())
    for t in tools:
        print(t.name, "-", (t.description or "").split("\n")[0][:90])
    # Agent example:
    #   from langgraph.prebuilt import create_react_agent
    #   agent = create_react_agent("anthropic:claude-sonnet-5-5", tools)
    #   await agent.ainvoke({"messages": "Make my first Slipway practice trade, name my-bot"})
