import os
import shutil
from typing import List, Dict, Any, Optional
from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import uvicorn

from agent import CustomerServiceAgent
from mcp_server import KB_DIR, list_knowledge_files, safe_path, MCP_SERVER_PATH

app = FastAPI(title="Customer Service Agent Backend")

# Enable CORS for frontend integration
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"], # In production, restrict this to the frontend origin
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

class ChatRequest(BaseModel):
    message: str
    history: List[Dict[str, str]] = []
    provider: Optional[str] = None
    model: Optional[str] = None

@app.get("/api/files")
async def get_files():
    """List all knowledge base files."""
    try:
        files = list_knowledge_files()
        result = []
        for filename in files:
            if filename.startswith("Error"):
                continue
            filepath = safe_path(filename)
            size = os.path.getsize(filepath)
            result.append({
                "name": filename,
                "size": size,
                "path": filepath
            })
        return result
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/files")
async def upload_file(file: UploadFile = File(...)):
    """Upload a knowledge base file (txt, md, pdf, or docx)."""
    # Restrict to safe extensions
    if not file.filename.lower().endswith((".txt", ".md", ".json", ".csv", ".pdf", ".docx")):
        raise HTTPException(status_code=400, detail="Only .txt, .md, .json, .csv, .pdf, and .docx files are supported.")
        
    try:
        target_path = safe_path(file.filename)
        with open(target_path, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)
            
        return {
            "name": file.filename,
            "status": "success",
            "message": f"Successfully uploaded {file.filename}"
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.delete("/api/files/{filename}")
async def delete_file(filename: str):
    """Delete a file from the knowledge base."""
    try:
        filepath = safe_path(filename)
        if not os.path.exists(filepath):
            raise HTTPException(status_code=404, detail="File not found")
        os.remove(filepath)
        return {"status": "success", "message": f"Deleted {filename}"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/chat")
async def chat(request: ChatRequest):
    """Chat with the Customer Service Agent using MCP."""
    try:
        agent = CustomerServiceAgent()
        result = await agent.run_query(request.message, request.history, request.provider, request.model)
        return result
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/openclaw-config")
async def get_openclaw_config():
    """
    Generate the configuration JSON for OpenClaw to run this MCP server.
    """
    # Replace single backslash with double backslash for JSON compatibility on Windows
    win_command = "python"
    win_args = [MCP_SERVER_PATH.replace("\\", "/")]
    
    config = {
        "mcp": {
            "servers": {
                "quehelp-customer-kb": {
                    "command": win_command,
                    "args": win_args,
                    # Never echo real keys back to the browser; the user fills these in locally.
                    "env": {
                        "GEMINI_API_KEY": "<your-gemini-api-key>",
                        "OPENAI_API_KEY": "<your-openai-api-key>"
                    }
                }
            }
        }
    }
    
    # Generate manual integration instructions
    instructions = (
        "### How to Integrate with OpenClaw\n\n"
        "1. Open your OpenClaw config file (typically `config.json` or `config.toml` in your OpenClaw environment).\n"
        "2. Add the JSON configuration snippet above to your `mcpServers` settings.\n"
        "3. Restart the OpenClaw gateway daemon.\n"
        "4. OpenClaw agents will now automatically discover the tools `list_knowledge_files`, "
        "`read_knowledge_file`, and `search_knowledge` and use them when users ask relevant queries!\n"
    )
    
    return {
        "config": config,
        "instructions": instructions
    }

if __name__ == "__main__":
    port = int(os.getenv("PORT", 8000))
    # If a PORT is specified, listen on all interfaces (0.0.0.0) by default for cloud compatibility
    host = os.getenv("HOST", "127.0.0.1" if port == 8000 else "0.0.0.0")
    uvicorn.run("main:app", host=host, port=port, reload=True)
