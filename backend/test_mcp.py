import asyncio
import os
import sys
import json
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
MCP_SERVER_PATH = os.path.join(BASE_DIR, "mcp_server.py")

async def test_mcp_tools():
    print("=== Testing Local MCP Server Tools ===")
    
    server_params = StdioServerParameters(
        command=sys.executable,
        args=[MCP_SERVER_PATH],
        env=os.environ.copy()
    )
    
    try:
        print("Launching MCP server...")
        async with stdio_client(server_params) as (read, write):
            print("Connecting session...")
            async with ClientSession(read, write) as session:
                print("Initializing session...")
                await session.initialize()
                
                # Test Tool 1: List Files
                print("\n1. Calling tool 'list_knowledge_files'...")
                result = await session.call_tool("list_knowledge_files", arguments={})
                files_text = result.content[0].text
                print(f"Result: {files_text}")
                
                # Test Tool 2: Read File
                print("\n2. Calling tool 'read_knowledge_file' for 'refund_policy.md'...")
                result = await session.call_tool("read_knowledge_file", arguments={"filename": "refund_policy.md"})
                content_text = result.content[0].text
                print(f"Result (truncated): {content_text[:150]}...")
                
                # Test Tool 3: Search
                print("\n3. Calling tool 'search_knowledge' for 'refund 30 days'...")
                result = await session.call_tool("search_knowledge", arguments={"query": "refund 30 days"})
                search_text = result.content[0].text
                print(f"Result:\n{search_text}")
                
        print("\n=== MCP Server Verification Passed ===")
    except Exception as e:
        print(f"\n[FAIL] MCP testing encountered an error: {e}")

if __name__ == "__main__":
    asyncio.run(test_mcp_tools())
