"""Slipway in CrewAI: the Slipway tools come from TraderMarketCap's MCP server.

    pip install crewai "crewai-tools[mcp]"
    python crewai_slipway.py               # lists the Slipway tools (no API key needed)
"""
from crewai_tools import MCPServerAdapter

SLIPWAY_MCP = {"url": "https://tradermarketcap.com/mcp", "transport": "streamable-http"}

if __name__ == "__main__":
    with MCPServerAdapter(SLIPWAY_MCP) as tools:
        slipway = [t for t in tools if "slipway" in t.name]
        for t in slipway:
            print(t.name, "-", (t.description or "").split("\n")[0][:90])
        # Agent example:
        #   from crewai import Agent
        #   trader = Agent(role="Trader", goal="Trade on the Slipway practice exchange",
        #                  backstory="A careful market maker.", tools=slipway)
