import os
import sys
import json
import asyncio
from typing import Dict, Any, List, Tuple, Optional
import google.generativeai as genai
import openai
from dotenv import load_dotenv
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

# Load environment variables
load_dotenv()

# Setup base paths
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
MCP_SERVER_PATH = os.path.join(BASE_DIR, "mcp_server.py")

class CustomerServiceAgent:
    def __init__(self):
        self.gemini_key = os.getenv("GEMINI_API_KEY")
        self.openai_key = os.getenv("OPENAI_API_KEY")
        self.use_mock = not (self.gemini_key or self.openai_key)
        
        # Configure APIs
        if self.gemini_key:
            genai.configure(api_key=self.gemini_key)
        if self.openai_key:
            openai.api_key = self.openai_key

    def _get_system_instruction(self) -> str:
        base_instruction = ""
        agents_path = os.path.join(BASE_DIR, "AGENTS.md")
        if os.path.exists(agents_path):
            try:
                with open(agents_path, "r", encoding="utf-8") as f:
                    base_instruction = f.read()
            except Exception as e:
                print(f"Error reading AGENTS.md: {e}")
                
        if not base_instruction:
            base_instruction = (
                "You are an expert customer service representative. "
                "You have access to a local knowledge base through MCP tools. "
                "You MUST search or read files from the knowledge base to answer user questions about policies, "
                "shipping, pricing, refund terms, etc. Do not make up facts. "
                "If the information is not in the knowledge base, state that clearly."
            )

        # Load skills from backend/skills/ directory
        skills_instruction = self._load_skills()

        system_prompt = (
            f"You must strictly follow the goals, behaviors, modules, and guidelines described in AGENTS.md below:\n\n"
            f"{base_instruction}\n\n"
        )

        if skills_instruction:
            system_prompt += (
                f"You are equipped with the following specialized skills. "
                f"Depending on the user's request, automatically trigger the appropriate skill rules:\n\n"
                f"{skills_instruction}\n\n"
            )

        system_prompt += (
            f"You have access to a local knowledge base through MCP tools. "
            f"You MUST use search_knowledge or read_knowledge_file to answer user questions. "
            f"If the information is not in the knowledge base, state that clearly.\n"
            f"CRITICAL: You must always reply in Traditional Chinese (繁體中文) under all circumstances."
        )

        return system_prompt

    def _load_skills(self) -> str:
        skills_dir = os.path.join(BASE_DIR, "skills")
        if not os.path.exists(skills_dir) or not os.path.isdir(skills_dir):
            return ""

        skills_content = []
        try:
            for item in sorted(os.listdir(skills_dir)):
                item_path = os.path.join(skills_dir, item)
                if os.path.isdir(item_path):
                    skill_md_path = os.path.join(item_path, "SKILL.md")
                    if os.path.exists(skill_md_path):
                        with open(skill_md_path, "r", encoding="utf-8") as f:
                            content = f.read()
                        
                        # Parse frontmatter and skill description
                        frontmatter, body = self._parse_frontmatter(content)
                        skill_name = frontmatter.get("name", item)
                        skill_desc = frontmatter.get("description", "")
                        
                        skill_block = f"### Skill: {skill_name}\n"
                        if skill_desc:
                            skill_block += f"Description: {skill_desc}\n\n"
                        skill_block += f"Rules & Guidelines:\n{body}\n"
                        
                        # Check for references
                        references_dir = os.path.join(item_path, "references")
                        if os.path.exists(references_dir) and os.path.isdir(references_dir):
                            ref_contents = []
                            for ref_file in sorted(os.listdir(references_dir)):
                                if ref_file.endswith((".md", ".txt")):
                                    ref_path = os.path.join(references_dir, ref_file)
                                    with open(ref_path, "r", encoding="utf-8") as rf:
                                        ref_contents.append(f"#### Reference ({ref_file}):\n{rf.read()}")
                            if ref_contents:
                                skill_block += "\nSupplementary References:\n" + "\n\n".join(ref_contents) + "\n"
                                
                        skills_content.append(skill_block)
        except Exception as e:
            print(f"Error loading skills: {e}")

        if skills_content:
            return "\n---\n\n".join(skills_content)
        return ""

    def _parse_frontmatter(self, content: str) -> Tuple[Dict[str, str], str]:
        """Parses a markdown string with optional YAML frontmatter bounded by --- lines."""
        frontmatter = {}
        body = content
        
        if content.startswith("---"):
            parts = content.split("---", 2)
            if len(parts) >= 3:
                yaml_block = parts[1]
                body = parts[2].strip()
                
                # Parse key-value pairs
                for line in yaml_block.split("\n"):
                    if ":" in line:
                        k, v = line.split(":", 1)
                        frontmatter[k.strip()] = v.strip().strip('"').strip("'")
                        
        return frontmatter, body

    async def run_query(self, user_message: str, chat_history: List[Dict[str, str]] = None, provider: str = None, model: str = None) -> Dict[str, Any]:
        """
        Run the agent loop:
        1. Start the MCP server as a subprocess.
        2. Initialize the MCP Client Session.
        3. Retrieve available tools from the MCP server.
        4. Pass the query and tools to the LLM (or mock engine).
        5. Execute tool calls requested by the LLM and return responses.
        6. Return final answer along with thought process logs.
        """
        if chat_history is None:
            chat_history = []
            
        logs = []
        final_answer = ""
        chosen_provider = "Mock"
        
        # Define connection to our python MCP server
        server_params = StdioServerParameters(
            command=sys.executable,
            args=[MCP_SERVER_PATH],
            env=os.environ.copy()
        )
        
        try:
            logs.append({"type": "status", "message": "Connecting to local MCP server..."})
            async with stdio_client(server_params) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    
                    # Discover tools from MCP
                    mcp_tools = await session.list_tools()
                    tools_list = mcp_tools.tools
                    logs.append({
                        "type": "status",
                        "message": f"Successfully connected. Discovered {len(tools_list)} MCP tools: {[t.name for t in tools_list]}"
                    })
                    
                    # Determine active provider pathway
                    active_provider = provider if provider in ["gemini", "openai", "ollama"] else "auto"
                    
                    if active_provider == "gemini":
                        final_answer, agent_logs = await self._run_gemini_agent(
                            user_message, chat_history, session, tools_list, model
                        )
                        logs.extend(agent_logs)
                        chosen_provider = f"Gemini ({model})" if model else "Gemini"
                    elif active_provider == "openai":
                        final_answer, agent_logs = await self._run_openai_agent(
                            user_message, chat_history, session, tools_list, model
                        )
                        logs.extend(agent_logs)
                        chosen_provider = f"OpenAI ({model})" if model else "OpenAI"
                    elif active_provider == "ollama":
                        final_answer, agent_logs = await self._run_ollama_agent(
                            user_message, chat_history, session, tools_list, model
                        )
                        logs.extend(agent_logs)
                        chosen_provider = f"Ollama ({model})" if model else "Ollama"
                    else: # "auto"
                        if self.use_mock:
                            final_answer, agent_logs = await self._run_mock_agent(
                                user_message, session, tools_list
                            )
                            logs.extend(agent_logs)
                            chosen_provider = "Mock"
                        else:
                            # 1. Try Gemini
                            if self.gemini_key:
                                try:
                                    logs.append({"type": "status", "message": "Trying Gemini agent..."})
                                    final_answer, agent_logs = await self._run_gemini_agent(
                                        user_message, chat_history, session, tools_list, model
                                    )
                                    logs.extend(agent_logs)
                                    chosen_provider = f"Gemini ({model})" if model else "Gemini"
                                except Exception as ge:
                                    logs.append({"type": "error", "message": f"Gemini API execution failed, falling back. Error: {ge}"})
                                    self.gemini_key = None
                                    
                            # 2. Try OpenAI
                            if not self.gemini_key and self.openai_key:
                                try:
                                    logs.append({"type": "status", "message": "Trying OpenAI agent..."})
                                    final_answer, agent_logs = await self._run_openai_agent(
                                        user_message, chat_history, session, tools_list, model
                                    )
                                    logs.extend(agent_logs)
                                    chosen_provider = f"OpenAI ({model})" if model else "OpenAI"
                                except Exception as oe:
                                    logs.append({"type": "error", "message": f"OpenAI API execution failed, falling back. Error: {oe}"})
                                    self.openai_key = None
                                    
                            # 3. Fallback to Ollama or Mock
                            if not self.gemini_key and not self.openai_key:
                                ollama_url = os.getenv("OLLAMA_API_BASE", "http://localhost:11434/v1")
                                ollama_working = False
                                import urllib.request
                                try:
                                    with urllib.request.urlopen(ollama_url.replace("/v1", ""), timeout=2.0) as response:
                                        if response.status == 200:
                                            ollama_working = True
                                except Exception:
                                    pass
                                    
                                if ollama_working:
                                    logs.append({"type": "status", "message": "Falling back to local Ollama agent..."})
                                    final_answer, agent_logs = await self._run_ollama_agent(
                                        user_message, chat_history, session, tools_list, model
                                    )
                                    logs.extend(agent_logs)
                                    chosen_provider = "Ollama (Fallback)"
                                else:
                                    logs.append({"type": "status", "message": "Falling back to mock search-agent..."})
                                    final_answer, agent_logs = await self._run_mock_agent(
                                        user_message, session, tools_list
                                    )
                                    logs.extend(agent_logs)
                                    chosen_provider = "Mock"
                            
        except Exception as e:
            import traceback
            traceback.print_exc()
            
            # Extract root cause from ExceptionGroup (TaskGroup errors) if applicable
            root_cause = e
            while hasattr(root_cause, "exceptions") and getattr(root_cause, "exceptions"):
                root_cause = root_cause.exceptions[0]
            
            err_msg = str(root_cause)
            if "ResourceExhausted" in err_msg or "429" in err_msg or "quota" in err_msg.lower():
                err_display = f"API Rate Limit Exceeded (429 ResourceExhausted). {err_msg}"
            else:
                err_display = str(root_cause)
                
            logs.append({"type": "error", "message": f"Agent runtime exception: {err_display}"})
            final_answer = f"Sorry, I encountered an internal error: {err_display}"
            
        return {
            "answer": final_answer,
            "logs": logs,
            "provider": chosen_provider
        }

    async def _run_mock_agent(self, query: str, session: ClientSession, tools: list) -> Tuple[str, List[Dict[str, Any]]]:
        """A high-quality heuristic fallback agent that calls MCP tools directly."""
        logs = []
        logs.append({"type": "thought", "message": "No API keys found. Running local mock agent with search tool calling."})
        
        # Search the knowledge base for relevant snippets
        logs.append({
            "type": "tool_call",
            "name": "search_knowledge",
            "arguments": {"query": query}
        })
        
        try:
            search_result = await session.call_tool("search_knowledge", arguments={"query": query})
            search_text = search_result.content[0].text if search_result.content else ""
            
            logs.append({
                "type": "tool_response",
                "name": "search_knowledge",
                "result": search_text[:300] + "..." if len(search_text) > 300 else search_text
            })
            
            # Check if we got actual matches
            if "No matches found" in search_text or "No knowledge base files" in search_text:
                # Let's list files to see if anything exists
                logs.append({
                    "type": "tool_call",
                    "name": "list_knowledge_files",
                    "arguments": {}
                })
                list_result = await session.call_tool("list_knowledge_files", arguments={})
                files_list = list_result.content[0].text if list_result.content else "[]"
                logs.append({
                    "type": "tool_response",
                    "name": "list_knowledge_files",
                    "result": files_list
                })
                
                answer = (
                    f"Hello! I searched our customer service documents for '{query}' but couldn't find a direct match.\n\n"
                    f"Available documents: {files_list}\n\n"
                    "How else can I assist you? Please upload relevant service manuals or policy documents in the Sidebar, and I will be happy to answer your questions!"
                )
            else:
                # Extract snippet content and present answer
                answer = (
                    f"Based on the files in our customer service knowledge base, here is what I found:\n\n"
                    f"{search_text}\n\n"
                    "*(Note: This response was generated by the local search-agent fallback engine since no LLM API keys are set. Configure GEMINI_API_KEY or OPENAI_API_KEY for conversational AI analysis.)*"
                )
        except Exception as e:
            logs.append({"type": "error", "message": f"Mock agent tool execution failed: {str(e)}"})
            answer = f"I failed to retrieve information from the knowledge base: {str(e)}"
            
        return answer, logs

    async def _run_gemini_agent(self, query: str, history: List[Dict[str, str]], session: ClientSession, tools: list, model_name: Optional[str] = None) -> Tuple[str, List[Dict[str, Any]]]:
        """Runs the agent loop using Gemini's API with function calling."""
        logs = []
        logs.append({"type": "thought", "message": "Initializing Gemini agent session..."})
        
        # Format tools for Gemini API
        # We can describe tools in the system instruction and use structured outputs or manual call
        # A simple, robust way is to use a structured text loop for tool execution, or standard SDK tool declarations.
        # Let's use standard tool definitions.
        gemini_tools = []
        for t in tools:
            # Convert JSON schema to Gemini tool format
            properties = {}
            required = []
            if t.inputSchema and "properties" in t.inputSchema:
                for prop_name, prop_data in t.inputSchema["properties"].items():
                    properties[prop_name] = {
                        "type": prop_data.get("type", "STRING").upper(),
                        "description": prop_data.get("description", "")
                    }
                required = t.inputSchema.get("required", [])
                
            gemini_tools.append({
                "function_declarations": [{
                    "name": t.name,
                    "description": t.description,
                    "parameters": {
                        "type": "OBJECT",
                        "properties": properties,
                        "required": required
                    }
                }]
            })
            
        # Initialize Gemini Model
        gemini_model = model_name or os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
        logs.append({"type": "thought", "message": f"Using Gemini model: {gemini_model}"})
        model = genai.GenerativeModel(
            model_name=gemini_model,
            system_instruction=self._get_system_instruction()
        )
        
        # Convert chat history to Gemini format
        contents = []
        for msg in history:
            contents.append({
                "role": "user" if msg["role"] == "user" else "model",
                "parts": [msg["content"]]
            })
        contents.append({"role": "user", "parts": [query]})
        
        # Loop for tool execution (Gemini can issue multiple function calls)
        for loop_count in range(5): # safety cap
            logs.append({"type": "thought", "message": f"Sending request to Gemini (turn {loop_count + 1})..."})
            
            # Call Gemini
            response = model.generate_content(
                contents=contents,
                tools=gemini_tools if gemini_tools else None
            )
            
            # Check if model wants to call a function
            function_calls = response.candidates[0].content.parts
            has_function_call = False
            
            # We construct the next turns
            model_parts = []
            
            for part in function_calls:
                if part.function_call:
                    has_function_call = True
                    fc = part.function_call
                    name = fc.name
                    args = dict(fc.args)
                    
                    logs.append({
                        "type": "tool_call",
                        "name": name,
                        "arguments": args
                    })
                    
                    # Execute tool call via MCP
                    try:
                        tool_result = await session.call_tool(name, arguments=args)
                        result_text = tool_result.content[0].text if tool_result.content else ""
                        logs.append({
                            "type": "tool_response",
                            "name": name,
                            "result": result_text[:500] + "..." if len(result_text) > 500 else result_text
                        })
                    except Exception as te:
                        result_text = f"Error executing tool: {str(te)}"
                        logs.append({"type": "error", "message": result_text})
                        
                    # Add function call to history
                    model_parts.append(part)
                    
                    # Append response to contents
                    contents.append({
                        "role": "model",
                        "parts": model_parts
                    })
                    
                    contents.append({
                        "role": "user",
                        "parts": [{
                            "function_response": {
                                "name": name,
                                "response": {"result": result_text}
                            }
                        }]
                    })
                    break # process one tool call at a time for simplicity
                else:
                    if part.text:
                        model_parts.append(part)
                        
            if not has_function_call:
                # No more tools to call, we have our final text
                final_answer = response.text
                return final_answer, logs
                
        return "Gemini Agent reached tool call limit without a final answer.", logs

    async def _run_openai_agent(self, query: str, history: List[Dict[str, str]], session: ClientSession, tools: list, model_name: Optional[str] = None) -> Tuple[str, List[Dict[str, Any]]]:
        """Runs the agent loop using OpenAI's API with function calling."""
        logs = []
        logs.append({"type": "thought", "message": "Initializing OpenAI agent session..."})
        
        client = openai.AsyncOpenAI(api_key=self.openai_key)
        
        # Format tools for OpenAI API
        openai_tools = []
        for t in tools:
            openai_tools.append({
                "type": "function",
                "function": {
                    "name": t.name,
                    "description": t.description,
                    "parameters": t.inputSchema
                }
            })
            
        messages = [
            {
                "role": "system",
                "content": self._get_system_instruction()
            }
        ]
        
        for msg in history:
            messages.append({"role": msg["role"], "content": msg["content"]})
            
        messages.append({"role": "user", "content": query})
        
        for loop_count in range(5):
            logs.append({"type": "thought", "message": f"Sending request to OpenAI (turn {loop_count + 1})..."})
            
            openai_model = model_name or os.getenv("OPENAI_MODEL", "gpt-4o-mini")
            response = await client.chat.completions.create(
                model=openai_model,
                messages=messages,
                tools=openai_tools if openai_tools else None,
                tool_choice="auto" if openai_tools else None
            )
            
            message = response.choices[0].message
            messages.append(message)
            
            if message.tool_calls:
                for tool_call in message.tool_calls:
                    name = tool_call.function.name
                    args = json.loads(tool_call.function.arguments)
                    
                    logs.append({
                        "type": "tool_call",
                        "name": name,
                        "arguments": args
                    })
                    
                    try:
                        tool_result = await session.call_tool(name, arguments=args)
                        result_text = tool_result.content[0].text if tool_result.content else ""
                        logs.append({
                            "type": "tool_response",
                            "name": name,
                            "result": result_text[:500] + "..." if len(result_text) > 500 else result_text
                        })
                    except Exception as te:
                        result_text = f"Error executing tool: {str(te)}"
                        logs.append({"type": "error", "message": result_text})
                        
                    messages.append({
                        "role": "tool",
                        "tool_call_id": tool_call.id,
                        "name": name,
                        "content": result_text
                    })
            else:
                # Final response obtained
                return message.content, logs
                
        return "OpenAI Agent reached tool call limit without a final answer.", logs

    async def _run_ollama_agent(self, query: str, history: List[Dict[str, str]], session: ClientSession, tools: list, model_name: Optional[str] = None) -> Tuple[str, List[Dict[str, Any]]]:
        """Runs the agent loop using Ollama's local API (OpenAI compatibility) with function calling."""
        logs = []
        logs.append({"type": "thought", "message": "Initializing Ollama agent session..."})
        
        # Get Ollama endpoint and model name from env variables, or use sensible defaults
        ollama_url = os.getenv("OLLAMA_API_BASE", "http://localhost:11434/v1")
        ollama_model = model_name or os.getenv("OLLAMA_MODEL", "qwen2.5")
        
        logs.append({"type": "thought", "message": f"Connecting to Ollama at {ollama_url} using model {ollama_model}"})
        
        client = openai.AsyncOpenAI(base_url=ollama_url, api_key="ollama")
        
        # Format tools for Ollama API
        openai_tools = []
        for t in tools:
            openai_tools.append({
                "type": "function",
                "function": {
                    "name": t.name,
                    "description": t.description,
                    "parameters": t.inputSchema
                }
            })
            
        messages = [
            {
                "role": "system",
                "content": self._get_system_instruction()
            }
        ]
        
        for msg in history:
            messages.append({"role": msg["role"], "content": msg["content"]})
            
        messages.append({"role": "user", "content": query})
        
        for loop_count in range(5):
            logs.append({"type": "thought", "message": f"Sending request to Ollama (turn {loop_count + 1})..."})
            
            try:
                response = await client.chat.completions.create(
                    model=ollama_model,
                    messages=messages,
                    tools=openai_tools if openai_tools else None,
                    tool_choice="auto" if openai_tools else None
                )
            except Exception as oe:
                err_msg = str(oe)
                # Check if the model simply does not support tool calling
                if "does not support tools" in err_msg or "invalid_request_error" in err_msg:
                    logs.append({
                        "type": "thought",
                        "message": f"Model '{ollama_model}' does not support tool calling. Falling back to standard chat completions."
                    })
                    response = await client.chat.completions.create(
                        model=ollama_model,
                        messages=messages
                    )
                # Friendly error suggestions for Ollama setup
                elif "ConnectionRefusedError" in err_msg or "Failed to establish a new connection" in err_msg or "connection error" in err_msg.lower():
                    raise Exception(
                        f"Failed to connect to Ollama. Make sure Ollama is running locally on your computer "
                        f"(usually at http://localhost:11434) and that you have started the Ollama service."
                    ) from oe
                elif "404" in err_msg or "model not found" in err_msg.lower():
                    raise Exception(
                        f"Ollama model '{ollama_model}' not found. Please run 'ollama pull {ollama_model}' "
                        f"in your terminal to download the model before chatting."
                    ) from oe
                else:
                    raise oe
            
            message = response.choices[0].message
            messages.append(message)
            
            if message.tool_calls:
                for tool_call in message.tool_calls:
                    name = tool_call.function.name
                    args = json.loads(tool_call.function.arguments)
                    
                    logs.append({
                        "type": "tool_call",
                        "name": name,
                        "arguments": args
                    })
                    
                    try:
                        tool_result = await session.call_tool(name, arguments=args)
                        result_text = tool_result.content[0].text if tool_result.content else ""
                        logs.append({
                            "type": "tool_response",
                            "name": name,
                            "result": result_text[:500] + "..." if len(result_text) > 500 else result_text
                        })
                    except Exception as te:
                        result_text = f"Error executing tool: {str(te)}"
                        logs.append({"type": "error", "message": result_text})
                        
                    messages.append({
                        "role": "tool",
                        "tool_call_id": tool_call.id,
                        "name": name,
                        "content": result_text
                    })
            else:
                # Final response obtained
                return message.content, logs
                
        return "Ollama Agent reached tool call limit without a final answer.", logs

# Test execution helper
if __name__ == "__main__":
    async def main():
        agent = CustomerServiceAgent()
        res = await agent.run_query("Hello, do we have a refund policy?")
        print(json.dumps(res, indent=2))
        
    asyncio.run(main())
