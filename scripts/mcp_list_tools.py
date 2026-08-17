"""Dev probe: print the MCP tool inventory and one schema."""
import anyio

from web.app.mcp_server import mcp


async def main():
    tools = await mcp.list_tools()
    for t in tools:
        print(f"- {t.name}: {(t.description or '').splitlines()[0][:90]}")
    search = next(t for t in tools if t.name == "search_hansard")
    print("\nsearch_hansard params:", sorted(search.inputSchema["properties"]))
    speech = next(t for t in tools if t.name == "get_speech")
    print("get_speech ids type:", speech.inputSchema["properties"]["ids"])

anyio.run(main)
