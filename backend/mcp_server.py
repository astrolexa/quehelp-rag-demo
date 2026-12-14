import os
import re
import fitz # PyMuPDF
import docx # python-docx
from mcp.server.fastmcp import FastMCP
from rag import query_rag

# Define the base directory for knowledge files
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
KB_DIR = os.path.join(BASE_DIR, "knowledge_base")
MCP_SERVER_PATH = os.path.abspath(__file__)

# Ensure knowledge base folder exists
os.makedirs(KB_DIR, exist_ok=True)

# Create FastMCP server instance
mcp = FastMCP("Customer Service Knowledge Base")

def safe_path(filename: str) -> str:
    """Resolve filename and ensure it stays inside KB_DIR."""
    # Prevent directory traversal attacks
    clean_name = os.path.basename(filename)
    return os.path.join(KB_DIR, clean_name)

def extract_text_from_pdf(filepath: str) -> str:
    """Extract text content from a PDF file."""
    try:
        with fitz.open(filepath) as pdf:
            text_parts = []
            for page in pdf:
                text_parts.append(page.get_text())
            return "\n".join(text_parts)
    except Exception as e:
        return f"Error parsing PDF file: {str(e)}"

def extract_text_from_docx(filepath: str) -> str:
    """Extract text content from a Word document."""
    try:
        doc = docx.Document(filepath)
        text_parts = [p.text for p in doc.paragraphs]
        return "\n".join(text_parts)
    except Exception as e:
        return f"Error parsing DOCX file: {str(e)}"

@mcp.tool()
def list_knowledge_files() -> list[str]:
    """
    List all supported files (text, markdown, pdf, docx, json, csv) in the knowledge base.
    
    Returns:
        A list of filenames.
    """
    try:
        files = []
        for file in os.listdir(KB_DIR):
            if file.lower().endswith((".txt", ".md", ".json", ".csv", ".pdf", ".docx")):
                files.append(file)
        return files
    except Exception as e:
        return [f"Error listing files: {str(e)}"]

@mcp.tool()
def read_knowledge_file(filename: str) -> str:
    """
    Read the entire content of a specific knowledge base file.
    Use this to read a policy, Q&A, or instruction guide file.
    
    Args:
        filename: The name of the file to read (e.g., 'refund_policy.md').
        
    Returns:
        The content of the file.
    """
    filepath = safe_path(filename)
    if not os.path.exists(filepath):
        return f"Error: File '{filename}' not found in the knowledge base."
    
    try:
        lower_name = filename.lower()
        if lower_name.endswith(".pdf"):
            return extract_text_from_pdf(filepath)
        elif lower_name.endswith(".docx"):
            return extract_text_from_docx(filepath)
        else:
            with open(filepath, "r", encoding="utf-8") as f:
                content = f.read()
            return content
    except Exception as e:
        return f"Error reading file '{filename}': {str(e)}"

@mcp.tool()
def search_knowledge(query: str) -> str:
    """
    Search the vector database of the knowledge base for matching queries and retrieve relevant answers with sources.
    Use this when you don't know which file contains the answer, or want to locate specific information.
    
    Args:
        query: The query or keywords to search (e.g., 'shipping price', 'refund policy').
        
    Returns:
        The retrieved answer and sources from the vector database.
    """
    try:
        files = list_knowledge_files()
        if not files or (len(files) == 1 and files[0].startswith("Error")):
            return "No knowledge base files found to search. Please upload some files first."
        
        # Perform vector database query
        return query_rag(query)
    except Exception as e:
        return f"Error executing search: {str(e)}"

if __name__ == "__main__":
    # When run as main, start the FastMCP stdio server
    mcp.run()
