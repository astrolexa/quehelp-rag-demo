import os
from pathlib import Path
import fitz # PyMuPDF (from pymupdf)
import docx  # python-docx
from dotenv import load_dotenv
from llama_index.core import Document, Settings, StorageContext, VectorStoreIndex
from llama_index.core import load_index_from_storage
from llama_index.core.node_parser import SentenceSplitter
from llama_index.embeddings.ollama import OllamaEmbedding
from llama_index.llms.ollama import Ollama

# Load environment variables
load_dotenv()

# Paths setup
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "knowledge_base")
VECTOR_DB_DIR = os.path.join(BASE_DIR, "vector_db")

# Model configuration matching Ollama running on system
LLM_MODEL = os.getenv("OLLAMA_LLM_MODEL", "llama3.2:latest")
EMBEDDED_MODEL = os.getenv("OLLAMA_EMBED_MODEL", "nomic-embed-text:latest")

CHUNK_SIZE = 1024
CHUNK_OVERLAP = 150
SIMILARITY_TOP_K = 3

_CONFIGURED = False

def configure_models():
    """Configure LlamaIndex global model and embedding settings based on available API keys."""
    global _CONFIGURED
    if _CONFIGURED:
        return
        
    gemini_key = os.getenv("GEMINI_API_KEY")
    openai_key = os.getenv("OPENAI_API_KEY")
    configured = False
    
    # 1. Try Gemini first
    if gemini_key:
        try:
            from llama_index.llms.google_genai import GoogleGenAI
            from llama_index.embeddings.google_genai import GoogleGenAIEmbedding
            
            gemini_model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
            llm = GoogleGenAI(model=gemini_model, api_key=gemini_key)
            embed_model = GoogleGenAIEmbedding(model_name="text-embedding-004", api_key=gemini_key)
            
            # Test connectivity/validity
            print("[RAG] Verifying Gemini API credentials...")
            embed_model.get_text_embedding("test")
            
            Settings.llm = llm
            Settings.embed_model = embed_model
            print(f"[RAG] Configured LlamaIndex with Gemini: {gemini_model}")
            configured = True
        except Exception as e:
            print(f"[RAG] Failed to initialize Gemini, falling back. Error: {e}")
            
    # 2. Try OpenAI next
    if not configured and openai_key:
        try:
            from llama_index.llms.openai import OpenAI
            from llama_index.embeddings.openai import OpenAIEmbedding
            
            openai_model = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
            llm = OpenAI(model=openai_model, api_key=openai_key, max_retries=0)
            # Use 5 seconds timeout and 0 retries to fail fast if OpenAI is blocked or out of quota
            embed_model = OpenAIEmbedding(model_name="text-embedding-3-small", api_key=openai_key, timeout=5.0, max_retries=0)
            
            # Test connectivity/validity
            print("[RAG] Verifying OpenAI API credentials...")
            embed_model.get_text_embedding("test")
            
            Settings.llm = llm
            Settings.embed_model = embed_model
            print(f"[RAG] Configured LlamaIndex with OpenAI: {openai_model}")
            configured = True
        except Exception as e:
            print(f"[RAG] Failed to initialize OpenAI, falling back. Error: {e}")
            
    # 3. Fallback to local Ollama
    if not configured:
        Settings.llm = Ollama(model=LLM_MODEL, request_timeout=300.0)
        Settings.embed_model = OllamaEmbedding(model_name=EMBEDDED_MODEL)
        print(f"[RAG] Configured LlamaIndex with local Ollama: {LLM_MODEL}")
        
    Settings.node_parser = SentenceSplitter(
        chunk_size=CHUNK_SIZE, 
        chunk_overlap=CHUNK_OVERLAP
    )
    _CONFIGURED = True

def load_documents(data_dir: str) -> list[Document]:
    """
    Read all PDFs, Markdown files, and text files from the data directory 
    and parse them into LlamaIndex Document nodes.
    """
    documents = []
    data_path = Path(data_dir)
    
    if not data_path.exists():
        return documents
        
    # 1. Read PDFs page by page so answers can cite the page number
    for pdf_path in data_path.glob("*.pdf"):
        try:
            with fitz.open(pdf_path) as pdf:
                for page_num, page in enumerate(pdf, start=1):
                    text = page.get_text("text")
                    
                    if not text.strip():
                        continue
                        
                    documents.append(
                        Document(
                            text=text,
                            metadata={
                                "source": pdf_path.name,
                                "page": page_num,
                            },
                        )
                    )
        except Exception as e:
            print(f"Error reading PDF {pdf_path}: {e}")
            
    # 2. Read Word documents (previously only the MCP tools could read them, so they were missing from the index)
    for docx_path in data_path.glob("*.docx"):
        try:
            text = "\n".join(p.text for p in docx.Document(docx_path).paragraphs if p.text.strip())
            if text.strip():
                documents.append(Document(text=text, metadata={"source": docx_path.name, "page": 1}))
        except Exception as e:
            print(f"Error reading DOCX {docx_path}: {e}")

    # 3. Read Markdown and Text files
    for ext in ["*.md", "*.txt", "*.json", "*.csv"]:
        for file_path in data_path.glob(ext):
            try:
                with open(file_path, "r", encoding="utf-8") as f:
                    text = f.read()
                
                if not text.strip():
                    continue
                    
                documents.append(
                    Document(
                        text=text,
                        metadata={
                            "source": file_path.name,
                            "page": 1,
                        },
                    )
                )
            except Exception as e:
                print(f"Error reading text file {file_path}: {e}")
                
    return documents

def get_active_vector_db_dir() -> str:
    """Get the model-specific directory inside VECTOR_DB_DIR to isolate vector indexes."""
    if not Settings.embed_model:
        configure_models()
    # Normalize model name for directory safety (e.g. models/text-embedding-004 -> models_text-embedding-004)
    model_name = getattr(Settings.embed_model, "model_name", "default")
    clean_name = model_name.replace("/", "_").replace(":", "_")
    active_dir = os.path.join(VECTOR_DB_DIR, clean_name)
    os.makedirs(active_dir, exist_ok=True)
    return active_dir

def build_or_load_index() -> VectorStoreIndex:
    """Build a VectorStoreIndex from documents or load from storage if it exists."""
    active_db_dir = get_active_vector_db_dir()
    vector_path = Path(active_db_dir)
    
    # Check if index already exists in model-specific folder
    if (vector_path / "index_store.json").exists():
        storage_context = StorageContext.from_defaults(
            persist_dir=active_db_dir
        )
        return load_index_from_storage(storage_context)
        
    # Otherwise, read documents and construct a new index
    documents = load_documents(DATA_DIR)
    
    storage_context = StorageContext.from_defaults()
    index = VectorStoreIndex.from_documents(
        documents,
        storage_context=storage_context,
    )
    # Persist the index
    storage_context.persist(persist_dir=active_db_dir)
    return index

def build_query_engine():
    """Configure models, build/load index, and return a query engine."""
    configure_models()
    index = build_or_load_index()
    
    return index.as_query_engine(
        similarity_top_k=SIMILARITY_TOP_K
    )

def query_rag(query_str: str) -> str:
    """
    High-level entry point to query the RAG system.
    """
    try:
        query_engine = build_query_engine()
        response = query_engine.query(query_str)
        
        # Parse output and format sources
        response_text = str(response)
        
        source_nodes = getattr(response, "source_nodes", [])
        sources_info = []
        
        for idx, node in enumerate(source_nodes):
            meta = node.node.metadata
            source_file = meta.get("source", "unknown")
            page_num = meta.get("page", 1)
            score = getattr(node, "score", None)
            score_text = f" (Similarity: {score:.3f})" if score is not None else ""
            sources_info.append(f"- Source {idx+1}: {source_file} (Page {page_num}){score_text}")
            
        if sources_info:
            response_text += "\n\n**Sources:**\n" + "\n".join(sources_info)
            
        return response_text
    except Exception as e:
        return f"Error executing LlamaIndex RAG query: {str(e)}"

def force_rebuild_index():
    """Helper function to clean old vector db files and rebuild index."""
    import shutil
    active_db_dir = get_active_vector_db_dir()
    if os.path.exists(active_db_dir):
        shutil.rmtree(active_db_dir)
    os.makedirs(active_db_dir, exist_ok=True)
    configure_models()
    index = build_or_load_index()
    return index
