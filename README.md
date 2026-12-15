# QueHelp：RAG 企業客服問答系統

以檢索增強生成（RAG）實作的客服問答系統。客服人員或顧客用自然語言提問，系統從企業知識庫（PDF、Word、Markdown）找出相關段落，再由大型語言模型依據這些段落回答，並附上引用來源。

知識庫同時以 **Model Context Protocol（MCP）** 包裝成工具，外部的 AI 助理也能查詢同一份知識庫。

**線上試用**：<https://quehelp-rag-demo.vercel.app>（存取碼 `QH876728`）

> 本 repo 為公開展示版。知識庫是虛構的「晴川生活家電」客服文件，公司、產品型號、地址與電話皆非真實。

## 架構

```mermaid
flowchart LR
    subgraph FE[前端 Vue 3 + TypeScript]
        UI[對話介面]
        KM[知識庫檔案管理]
    end
    subgraph BE[後端 FastAPI]
        API[REST API]
        AG[Agent<br/>工具呼叫迴圈]
        SK[Skills<br/>情境規則]
    end
    subgraph MCP[MCP Server（stdio）]
        T1[list_knowledge_files]
        T2[read_knowledge_file]
        T3[search_knowledge]
    end
    subgraph RAG[RAG（LlamaIndex）]
        LD[文件載入<br/>PDF / DOCX / MD]
        SP[切塊<br/>SentenceSplitter]
        VI[(向量索引)]
    end
    LLM[LLM<br/>Gemini / OpenAI / Ollama]
    EXT[外部 AI 助理]

    UI --> API --> AG
    KM --> API
    SK -.-> AG
    AG <-->|JSON-RPC| MCP
    AG <--> LLM
    T3 --> VI
    LD --> SP --> VI
    T1 & T2 --> LD
    EXT -.->|同一個 MCP Server| MCP
```

**一次問答的流程**

1. 前端把問題與對話紀錄送到 `/api/chat`。
2. Agent 組出系統提示詞（`AGENTS.md`），並依問題套用 `skills/` 中對應的情境規則（例如退貨、會員權益）。
3. LLM 決定要呼叫哪個 MCP 工具：先 `search_knowledge` 做向量檢索，需要時再 `read_knowledge_file` 讀整份文件。
4. 檢索結果連同來源檔名、頁碼、相似度交回 LLM 產生回答，最多 5 輪工具呼叫。

## 設計重點

| 項目 | 做法 | 原因 |
|---|---|---|
| 模型可替換 | 依序嘗試 Gemini → OpenAI → 本機 Ollama，啟動時先以一次 embedding 驗證金鑰 | 金鑰失效或額度用完時自動降級，離線也能測試 |
| 索引依模型分開存放 | `vector_db/<embedding 模型名稱>/` | 換 embedding 模型時，不會誤用不同維度的舊索引 |
| 回答附來源 | 每段檢索結果帶檔名、頁碼與相似度 | 客服可以回頭核對原文，降低「看起來很合理但是錯的」回答 |
| 工具化（MCP） | 知識庫的列出、讀取、搜尋包成 MCP 工具 | 同一份知識庫可同時供本系統與其他 AI 助理使用，不必各自實作 |
| 情境規則（Skills） | `skills/*/SKILL.md` 以 frontmatter 描述觸發情境 | 新增客服流程只要加一個 Markdown 檔，不需改程式 |
| 金鑰不離開後端 | 金鑰只放在 `backend/.env`；MCP 設定範本只回傳佔位字串 | 避免金鑰透過 API 回應外流 |

## LINE 整合（n8n）

`integrations/n8n/` 收錄以 n8n 串接 LINE Messaging API 的流程：LINE 對話機器人（可改接本系統的 `/api/chat`），以及定時彙整新聞推播到 LINE。流程圖與設定方式見 [integrations/n8n/README.md](integrations/n8n/README.md)。

## 另一種實作：Dify 工單客服流程

同樣是 RAG 客服，[docs/dify-workflow.md](docs/dify-workflow.md) 介紹以 Dify Chatflow 實作的版本（情境為虛構）。內容包括：
- 16 個節點的工作流：截圖理解、意圖分類、雙層防禦、雲端／地端雙模型切換
- Parent-Child 切塊與 Hybrid Search 的設計
- 從失敗案例反推的 Prompt 規則
- 46 個版本的迭代紀錄

## 評估

RAG 最難的不是「能回答」，而是確認回答**對不對**。`eval/` 放了 22 題問答集，每題標註正確答案所在的文件與關鍵事實（金額、天數、期限），用來比較不同設定對檢索結果的影響。

```bash
python eval/run_eval.py                        # 比較不同切塊大小的檢索命中率
python eval/run_eval.py --answer --chunk 256   # 另外檢查回答是否包含正確事實
```

- **Hit@3**：正確文件出現在前 3 個檢索結果中的比例
- **MRR**：正確文件第一次出現名次的倒數平均，越接近 1 表示排得越前面

**結果**（本機 Ollama，top_k = 3，LLM：llama3.2 3B）

| Embedding 模型 | 切塊 128 | 切塊 256 | 切塊 512 | 切塊 1024 | 回答正確率（切塊 512） |
|---|---|---|---|---|---|
| nomic-embed-text（英文為主） | 77%／0.62 | 77%／0.64 | 77%／0.67 | 82%／0.61 | 50% |
| bge-m3（多語言） | 100%／1.00 | 100%／0.98 | 100%／0.98 | 100%／1.00 | 68% |

表格中切塊欄位為「Hit@3／MRR」。

**觀察**

1. **檢索錯誤主要來自 embedding 模型，而不是切塊大小。** 使用 nomic-embed-text 時，四種切塊大小的命中率都在 77% 到 82%；錯誤集中在中文同義說法：
   - 問「冰箱可以配送到**金門**嗎？」，文件寫的是「**離島**（澎湖、金門、馬祖）」。
   - 問「消費**一萬元**以上可以分幾期？」，文件寫的是「滿 **NT$10,000**」。

   換成多語言的 bge-m3 後，22 題全部檢索到正確文件。

2. **檢索正確之後，瓶頸移到生成階段。** 回答正確率從 50% 提升到 68%，剩下的錯誤是模型讀到了正確段落卻推論錯誤。例如「冰箱可以配送到金門嗎？」，模型回答「可以，需加收 NT$300」：它套用了離島運費規則，卻漏掉同一段的「大型家電不配送至離島」。這類「一般規則＋例外條款」的文件，正是客服最容易出錯的地方。

3. **檢索失敗時，模型會編出看似合理的答案。** 使用 nomic-embed-text 時，問「免運門檻？」回答「超過 500 元」（實際為 NT$1,500）。系統沒有在「找不到依據」時拒答，對客服情境風險很高。

4. **自動評分本身也需要驗證。** 「已拆封的濾網不適用無條件退貨」意思正確，但不含關鍵字「耗材」而被判錯；以 bge-m3 的結果人工複核，22 題中約 3 題屬於這類誤判。關鍵字比對適合快速比較設定，最終仍需人工抽查或改用語意比對。

**線上版結果**（`web/`：Gemini embedding + Neon pgvector + gemini-2.5-flash，提示詞要求先檢查例外條款、找不到依據時拒答）

```bash
python eval/run_eval_online.py   # 對已部署的線上版跑同一份 22 題
```

| 項目 | 結果 |
|---|---|
| 檢索命中（前 4 段） | 22／22（100%） |
| 回答包含關鍵事實 | 22／22（100%） |

先前本機版答錯的「冰箱可以配送到金門嗎？」，線上版正確回答「大型家電不配送至離島」；範圍外的問題（例如「特休可以預支嗎？」）則回覆固定的拒答句，不會編造答案。

**下一步**：比較較大的生成模型、在提示詞要求「先列出依據再回答」、加入「依據不足時拒答」的判斷，並擴充評估集。這也是我想進一步研究的問題：**如何用可重現的方式評估並改善企業 RAG 系統的可靠度**。

## 執行方式

需要 Python 3.11 以上、Node.js 20 以上。沒有 API 金鑰時會使用本機 [Ollama](https://ollama.com)（需先 `ollama pull llama3.2` 與 `ollama pull nomic-embed-text`）。

```bash
# 後端
cd backend
pip install -r requirements.txt
cp .env.example .env          # 選填：填入 GEMINI_API_KEY 或 OPENAI_API_KEY
python main.py                # http://127.0.0.1:8000

# 前端（另開終端機）
cd frontend
npm install
npm run dev                   # http://localhost:5173
```

單獨測試 MCP 工具：`python backend/test_mcp.py`

## 環境變數

| 變數 | 說明 |
|---|---|
| `GEMINI_API_KEY` / `GEMINI_MODEL` | 使用 Gemini（預設 gemini-2.5-flash） |
| `OPENAI_API_KEY` / `OPENAI_MODEL` | 使用 OpenAI（預設 gpt-4o-mini） |
| `OLLAMA_LLM_MODEL` / `OLLAMA_EMBED_MODEL` | 本機 Ollama 模型（預設 llama3.2、nomic-embed-text；中文知識庫建議 embedding 改用 `bge-m3`） |

## 線上版（web/）

為了讓沒有安裝環境的人也能試用，`web/` 是部署在 Vercel 的精簡版：

- `public/index.html`：輸入存取碼後即可提問，回答附引用來源。
- `api/chat.py`：Python serverless function，檢索 Neon pgvector 後交給 Gemini 回答。API key 只存在伺服器端環境變數。
- `scripts/build_index.py`：把 `backend/knowledge_base` 切塊、轉向量後寫入 Neon。

公開 API 最大的風險是被濫用而產生費用，因此加了多層防護：

| 防護 | 做法 |
|---|---|
| 存取碼 | 沒有存取碼不呼叫任何外部 API |
| 限流 | 單一 IP 每分鐘 6 次、全站每日 200 次 |
| 相同問題快取 | 7 天內相同問題直接回傳，不消耗額度 |
| 自動熔斷 | 5 分鐘內失敗 5 次或遭上游限流，暫停呼叫 10 分鐘 |
| 緊急開關 | 環境變數 `CHAT_ENABLED=false` 立即停用 |
| 免費額度 key | 使用未綁定帳單的 Gemini key，超量只會被拒絕，不會產生費用 |

## 已知限制

- 上傳新文件後，需刪除 `backend/vector_db/` 重建索引，新內容才會被檢索到。
- 上傳與刪除 API 沒有權限控管，僅適合本機或內部測試環境。
- 評估集只有 22 題，用來比較設定差異，不足以代表正式環境的表現。

## 檔案結構

```
backend/
  main.py             FastAPI 端點
  agent.py            Agent：系統提示詞、Skills、各家 LLM 的工具呼叫迴圈
  mcp_server.py       MCP Server：知識庫工具
  rag.py              文件載入、切塊、向量索引、查詢
  AGENTS.md           客服角色與回答準則
  skills/             情境規則
  knowledge_base/     虛構的範例知識庫
frontend/             Vue 3 + TypeScript 介面
eval/                 問答評估集與評估程式（run_eval_online.py 測線上版）
web/                  Vercel 線上版（前端、serverless API、建索引腳本）
integrations/n8n/     n8n × LINE 對話機器人與新聞推播流程
```
