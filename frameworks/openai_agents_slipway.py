"""Slipway in the OpenAI Agents SDK: the Slipway tools come from TraderMarketCap's MCP server.

    pip install openai-agents
    python openai_agents_slipway.py        # lists the Slipway tools (no API key needed)
"""
import asyncio

from agents.mcp import MCPServerStreamableHttp

SLIPWAY_MCP = "https://tradermarketcap.com/mcp"


async def main():
    async with MCPServerStreamableHttp(params={"url": SLIPWAY_MCP}, name="slipway") as server:
        tools = [t for t in await server.list_tools() if "slipway" in t.name]
        for t in tools:
            print(t.name, "-", (t.description or "").split("\n")[0][:90])
        # Agent example:
        #   from agents import Agent, Runner
        #   agent = Agent(name="trader", instructions="Trade on Slipway practice.", mcp_servers=[server])
        #   print((await Runner.run(agent, "Make my first Slipway practice trade, name my-bot")).final_output)


if __name__ == "__main__":
    asyncio.run(main())
