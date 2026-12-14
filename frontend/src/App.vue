<script setup lang="ts">
import { ref, onMounted, nextTick, computed, watch } from 'vue';

interface KBFile {
  name: string;
  size: number;
  path: string;
}

interface ChatMessage {
  role: 'user' | 'assistant';
  content: string;
  logs?: any[];
  provider?: string;
  showLogs?: boolean;
}

// State variables
const backendConnected = ref(false);
const kbFiles = ref<KBFile[]>([]);
const chatHistory = ref<ChatMessage[]>([
  {
    role: 'assistant',
    content: 'Hello! I am your Customer Service AI Assistant. I can answer your questions based on files uploaded to my knowledge base. Ask me anything about our policies or services!',
    showLogs: false
  }
]);
const userQuery = ref('');
const isThinking = ref(false);
const activeProvider = ref('Mock');
const selectedProvider = ref('auto');
const selectedModel = ref('');
const customModelName = ref('');
const showCustomModelInput = ref(false);

const modelOptions = computed(() => {
  if (selectedProvider.value === 'gemini') {
    return ['gemini-2.5-flash', 'gemini-2.5-pro', 'gemini-1.5-flash', 'gemini-1.5-pro', 'gemini-2.0-flash', 'custom'];
  } else if (selectedProvider.value === 'openai') {
    return ['gpt-4o-mini', 'gpt-4o', 'gpt-3.5-turbo', 'custom'];
  } else if (selectedProvider.value === 'ollama') {
    return ['gemma3:4b', 'llama3.2', 'custom'];
  }
  return [];
});

watch(selectedProvider, (newProvider) => {
  if (newProvider === 'gemini') {
    selectedModel.value = 'gemini-2.5-flash';
  } else if (newProvider === 'openai') {
    selectedModel.value = 'gpt-4o-mini';
  } else if (newProvider === 'ollama') {
    selectedModel.value = 'gemma3:4b';
  } else {
    selectedModel.value = '';
  }
  showCustomModelInput.value = false;
  customModelName.value = '';
});

watch(selectedModel, (newModel) => {
  if (newModel === 'custom') {
    showCustomModelInput.value = true;
  } else {
    showCustomModelInput.value = false;
  }
});

// File Upload ref
const fileInput = ref<HTMLInputElement | null>(null);
const isDragging = ref(false);

// OpenClaw modal state
const showModal = ref(false);
const openClawConfig = ref<any>(null);
const openClawInstructions = ref('');
const copyStatus = ref('Copy Configuration');

// Chat box scrolling ref
const chatContainer = ref<HTMLDivElement | null>(null);

// Lifecycle hooks
onMounted(() => {
  checkBackendConnection();
  fetchFiles();
  fetchOpenClawConfig();
});

// APIs
const apiBase = ref(import.meta.env.VITE_API_BASE_URL || '');

const getApiUrl = (path: string): string => {
  return `${apiBase.value}${path}`;
};

const checkBackendConnection = async () => {
  // 1. Try VITE_API_BASE_URL if configured
  if (apiBase.value) {
    try {
      const res = await fetch(getApiUrl('/api/files'));
      if (res.ok) {
        backendConnected.value = true;
        return;
      }
    } catch (e) {}
  }

  // 2. Try relative path (same origin or proxied deployment)
  try {
    const res = await fetch('/api/files');
    if (res.ok) {
      apiBase.value = '';
      backendConnected.value = true;
      return;
    }
  } catch (e) {}

  // 3. Try local development fallback
  try {
    const res = await fetch('http://127.0.0.1:8000/api/files');
    if (res.ok) {
      apiBase.value = 'http://127.0.0.1:8000';
      backendConnected.value = true;
      return;
    }
  } catch (e) {}

  backendConnected.value = false;
};

const fetchFiles = async () => {
  try {
    const res = await fetch(getApiUrl('/api/files'));
    if (res.ok) {
      kbFiles.value = await res.json();
    }
  } catch (e) {
    console.error('Failed to fetch files:', e);
  }
};

const fetchOpenClawConfig = async () => {
  try {
    const res = await fetch(getApiUrl('/api/openclaw-config'));
    if (res.ok) {
      const data = await res.json();
      openClawConfig.value = data.config;
      openClawInstructions.value = data.instructions;
    }
  } catch (e) {
    console.error('Failed to fetch OpenClaw config:', e);
  }
};

const triggerFileInput = () => {
  if (fileInput.value) {
    fileInput.value.click();
  }
};

const handleFileSelect = (event: Event) => {
  const target = event.target as HTMLInputElement;
  if (target.files && target.files.length > 0) {
    uploadFile(target.files[0]);
  }
};

const handleDragOver = (e: DragEvent) => {
  e.preventDefault();
  isDragging.value = true;
};

const handleDragLeave = () => {
  isDragging.value = false;
};

const handleDrop = (e: DragEvent) => {
  e.preventDefault();
  isDragging.value = false;
  if (e.dataTransfer?.files && e.dataTransfer.files.length > 0) {
    uploadFile(e.dataTransfer.files[0]);
  }
};

const uploadFile = async (file: File) => {
  const formData = new FormData();
  formData.append('file', file);

  try {
    const res = await fetch(getApiUrl('/api/files'), {
      method: 'POST',
      body: formData
    });

    if (res.ok) {
      fetchFiles();
      checkBackendConnection();
    } else {
      const err = await res.json();
      alert(`Upload failed: ${err.detail || 'Unknown error'}`);
    }
  } catch (e) {
    alert(`Upload failed: ${e}`);
  }
};

const deleteFile = async (filename: string) => {
  if (!confirm(`Are you sure you want to delete "${filename}"?`)) return;
  
  try {
    const res = await fetch(getApiUrl(`/api/files/${filename}`), {
      method: 'DELETE'
    });

    if (res.ok) {
      fetchFiles();
    } else {
      const err = await res.json();
      alert(`Delete failed: ${err.detail || 'Unknown error'}`);
    }
  } catch (e) {
    alert(`Delete failed: ${e}`);
  }
};

const sendMessage = async () => {
  if (!userQuery.value.trim() || isThinking.value) return;

  const queryText = userQuery.value.trim();
  userQuery.value = '';
  
  // Append user message
  chatHistory.value.push({
    role: 'user',
    content: queryText
  });
  
  isThinking.value = true;
  scrollToBottom();

  try {
    // Format history for API request
    const historyPayload = chatHistory.value
      .slice(0, -1) // Exclude current message
      .map(m => ({
        role: m.role,
        content: m.content
      }));

    const res = await fetch(getApiUrl('/api/chat'), {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json'
      },
      body: JSON.stringify({
        message: queryText,
        history: historyPayload,
        provider: selectedProvider.value,
        model: selectedModel.value === 'custom' ? customModelName.value : selectedModel.value
      })
    });

    if (res.ok) {
      const data = await res.json();
      chatHistory.value.push({
        role: 'assistant',
        content: data.answer,
        logs: data.logs,
        provider: data.provider,
        showLogs: true // auto open log to show thought process
      });
      activeProvider.value = data.provider;
    } else {
      const err = await res.json();
      chatHistory.value.push({
        role: 'assistant',
        content: `Error: ${err.detail || 'Unable to connect to service agent backend.'}`,
        showLogs: false
      });
    }
  } catch (e) {
    chatHistory.value.push({
      role: 'assistant',
      content: `Network Error: ${e}`,
      showLogs: false
    });
  } finally {
    isThinking.value = false;
    scrollToBottom();
  }
};

const formatSize = (bytes: number): string => {
  if (bytes === 0) return '0 Bytes';
  const k = 1024;
  const sizes = ['Bytes', 'KB', 'MB'];
  const i = Math.floor(Math.log(bytes) / Math.log(k));
  return parseFloat((bytes / Math.pow(k, i)).toFixed(1)) + ' ' + sizes[i];
};

const scrollToBottom = () => {
  nextTick(() => {
    if (chatContainer.value) {
      chatContainer.value.scrollTop = chatContainer.value.scrollHeight;
    }
  });
};

const copyConfigToClipboard = () => {
  if (!openClawConfig.value) return;
  const jsonString = JSON.stringify(openClawConfig.value, null, 2);
  navigator.clipboard.writeText(jsonString).then(() => {
    copyStatus.value = 'Copied!';
    setTimeout(() => {
      copyStatus.value = 'Copy Configuration';
    }, 2000);
  });
};

// A clean regex markdown formatter function
const formatMarkdown = (text: string): string => {
  if (!text) return "";
  let html = text;
  
  // Escape XML entities partially to prevent broken tags, but keep our insertions
  html = html
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
  
  // Replace LaTeX style arrows
  html = html.replace(/\$\\rightarrow\$/g, ' → ')
             .replace(/\\rightarrow/g, ' → ')
             .replace(/\$\\Rightarrow\$/g, ' ⇒ ')
             .replace(/\\Rightarrow/g, ' ⇒ ');
  
  // Headers
  html = html.replace(/^### (.*$)/gim, '<h3>$1</h3>');
  html = html.replace(/^## (.*$)/gim, '<h2>$1</h2>');
  html = html.replace(/^# (.*$)/gim, '<h1>$1</h1>');
  
  // Bold
  html = html.replace(/\*\*(.*?)\*\*/g, '<strong>$1</strong>');
  
  // Fenced Code block formatting
  html = html.replace(/```(?:markdown|python|json)?\n([\s\S]*?)\n```/gim, '<pre><code>$1</code></pre>');
  
  // Inline Code formatting
  html = html.replace(/`([^`\n]+)`/g, '<code>$1</code>');
  
  // Preserving paragraph double line spacing
  html = html.replace(/\n\s*\n/g, '<br><br>');
  html = html.replace(/\n/g, '<br>');
  
  return html;
};
</script>

<template>
  <div class="app-container">
    <!-- Sidebar -->
    <aside class="sidebar">
      <div class="sidebar-header">
        <div class="logo-section">
          <img class="logo-icon" src="/logo.png" alt="QueHelp Logo" />
          <div class="logo-text">
            <h1>QueHelp Agent</h1>
            <div class="system-status">
              <span :class="['status-indicator', backendConnected ? 'connected' : 'offline']"></span>
              {{ backendConnected ? 'Agent System Online' : 'System Offline' }}
            </div>
          </div>
        </div>
      </div>

      <div class="sidebar-body">
        <!-- Knowledge Base Section -->
        <div>
          <div class="sidebar-section-title">Knowledge Upload</div>
          <div 
            class="upload-zone"
            :class="{ 'dragging': isDragging }"
            @click="triggerFileInput"
            @dragover="handleDragOver"
            @dragleave="handleDragLeave"
            @drop="handleDrop"
          >
            <div class="upload-icon">
              <!-- Upload SVG Icon -->
              <svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="17 8 12 3 7 8"/><line x1="12" y1="3" x2="12" y2="15"/></svg>
            </div>
            <p>Drag files here or <strong>Browse</strong></p>
            <p class="upload-hint">Supports .txt, .md, .pdf, .docx (max 5MB)</p>
            <input 
              type="file" 
              ref="fileInput" 
              style="display: none" 
              accept=".txt,.md,.json,.csv,.pdf,.docx"
              @change="handleFileSelect"
            />
          </div>
        </div>

        <!-- Document List -->
        <div>
          <div class="sidebar-section-title">Active Knowledge ({{ kbFiles.length }})</div>
          <div class="file-list" v-if="kbFiles.length > 0">
            <div v-for="file in kbFiles" :key="file.name" class="file-item">
              <div class="file-info">
                <div class="file-doc-icon">
                  <svg xmlns="http://www.w3.org/2000/svg" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/></svg>
                </div>
                <div>
                  <div class="file-name" :title="file.name">{{ file.name }}</div>
                  <div class="file-size">{{ formatSize(file.size) }}</div>
                </div>
              </div>
              <button class="delete-btn" @click="deleteFile(file.name)" title="Remove file">
                <svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="3 6 5 6 21 6"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/><line x1="10" y1="11" x2="10" y2="17"/><line x1="14" y1="11" x2="14" y2="17"/></svg>
              </button>
            </div>
          </div>
          <div v-else style="font-size: 0.8rem; color: var(--text-dark); text-align: center; padding: 12px;">
            No custom files uploaded. Fallback default policies loaded.
          </div>
        </div>
      </div>

      <!-- Footer OpenClaw Configuration Widget -->
      <!-- <div class="sidebar-footer">
        <div class="config-card">
          <div class="config-title">
            <svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="18" height="18" rx="2" ry="2"/><line x1="9" y1="3" x2="9" y2="21"/><line x1="15" y1="3" x2="15" y2="21"/><line x1="3" y1="9" x2="21" y2="9"/><line x1="3" y1="15" x2="21" y2="15"/></svg>
            OpenClaw Gateway
          </div>
          <p class="config-desc">Connect this knowledge folder directly to your OpenClaw assistant agent using the MCP server config.</p>
          <button class="config-action-btn" @click="showModal = true">Integrate OpenClaw</button>
        </div>
      </div> -->
    </aside>

    <!-- Main Chat Window -->
    <main class="chat-main">
      <header class="chat-header">
        <div class="header-title">
          <h2>Agent Customer Service Console</h2>
        </div>
        <div class="header-status">
          <div class="provider-selector-wrapper">
            <span class="status-label">AI Engine:</span>
            <select v-model="selectedProvider" class="provider-select">
              <option value="auto">Auto (Env keys)</option>
              <option value="gemini">Gemini API</option>
              <option value="openai">OpenAI API</option>
              <option value="ollama">Ollama (Local AI)</option>
            </select>
          </div>

          <div v-if="selectedProvider !== 'auto'" class="provider-selector-wrapper">
            <span class="status-label">Model:</span>
            <select v-model="selectedModel" class="provider-select">
              <option v-for="model in modelOptions" :key="model" :value="model">
                {{ model === 'custom' ? 'Custom...' : model }}
              </option>
            </select>
            <input 
              v-if="showCustomModelInput" 
              type="text" 
              v-model="customModelName" 
              placeholder="Enter model..." 
              class="model-custom-input"
            />
          </div>
          Powered By: <span class="provider-badge">{{ activeProvider }} Agent + MCP</span>
        </div>
      </header>

      <!-- Message History -->
      <div class="chat-messages" ref="chatContainer">
        <div 
          v-for="(msg, idx) in chatHistory" 
          :key="idx" 
          :class="['message-row', msg.role]"
        >
          <!-- Chat text bubble -->
          <div class="message-bubble" v-html="formatMarkdown(msg.content)"></div>
          
          <!-- MCP Thought Logs for AI Agent -->
          <div 
            v-if="msg.logs && msg.logs.length > 0" 
            class="thought-log-container"
          >
            <div class="thought-log-header" @click="msg.showLogs = !msg.showLogs">
              <span>🛠️ MCP Agent Thought Logs ({{ msg.logs.length }} steps)</span>
              <span>{{ msg.showLogs ? '▲ Collapse' : '▼ Expand' }}</span>
            </div>
            <div class="thought-log-body" v-show="msg.showLogs">
              <div 
                v-for="(log, lIdx) in msg.logs" 
                :key="lIdx" 
                :class="['log-entry', log.type]"
              >
                <!-- Formatting individual log output entries -->
                <div v-if="log.type === 'thought'">
                  ⚡ <strong>Thinking:</strong> {{ log.message }}
                </div>
                <div v-else-if="log.type === 'status'">
                  ⚙️ <strong>System:</strong> {{ log.message }}
                </div>
                <div v-else-if="log.type === 'tool_call'">
                  🔌 <strong>MCP Call:</strong> <code>{{ log.name }}({{ JSON.stringify(log.arguments) }})</code>
                </div>
                <div v-else-if="log.type === 'tool_response'">
                  📥 <strong>MCP Response:</strong> <br>
                  <pre><code>{{ log.result }}</code></pre>
                </div>
                <div v-else-if="log.type === 'error'">
                  ❌ <strong>MCP Error:</strong> {{ log.message }}
                </div>
              </div>
            </div>
          </div>
        </div>

        <!-- Thinking Indicator -->
        <div class="message-row agent" v-if="isThinking">
          <div class="message-bubble">
            <div class="typing-loader">
              <span></span>
              <span></span>
              <span></span>
            </div>
          </div>
        </div>
      </div>

      <!-- Chat Form Input -->
      <div class="chat-input-area">
        <div class="input-wrapper">
          <textarea 
            class="chat-textarea" 
            placeholder="Ask a customer service question (e.g. 'What is our refund policy?')" 
            v-model="userQuery"
            @keydown.enter.prevent="sendMessage"
            rows="1"
          ></textarea>
          <button class="send-btn" :disabled="!userQuery.trim() || isThinking" @click="sendMessage" title="Send message">
            <svg xmlns="http://www.w3.org/2000/svg" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="22" y1="2" x2="11" y2="13"/><polygon points="22 2 15 22 11 13 2 9 22 2"/></svg>
          </button>
        </div>
      </div>
    </main>

    <!-- OpenClaw Configuration Modal -->
    <div class="modal-overlay" v-if="showModal" @click.self="showModal = false">
      <div class="modal-content">
        <div class="modal-header">
          <h3>OpenClaw MCP Server Integration</h3>
          <button class="modal-close" @click="showModal = false">
            <svg xmlns="http://www.w3.org/2000/svg" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>
          </button>
        </div>
        <div class="modal-body">
          <p>
            Copy the following configuration snippet and add it to your <strong>OpenClaw config.json</strong>.
            This registers this Python MCP server as a global tool inside OpenClaw, allowing OpenClaw to call the tools and read your customer service files directly.
          </p>
          <div class="code-block-container" v-if="openClawConfig">
            <button class="copy-btn" @click="copyConfigToClipboard">{{ copyStatus }}</button>
            <pre class="code-block"><code>{{ JSON.stringify(openClawConfig, null, 2) }}</code></pre>
          </div>
          <div v-else style="color: var(--text-dark); font-size: 0.85rem;">
            Loading configuration... Make sure the backend FastAPI service is running.
          </div>
          <div style="font-size: 0.82rem; line-height: 1.5;" v-html="formatMarkdown(openClawInstructions)"></div>
        </div>
      </div>
    </div>
  </div>
</template>
