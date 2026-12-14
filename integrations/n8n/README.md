# n8n × LINE 自動化流程

用 [n8n](https://n8n.io)（自架，Docker）串接 LINE Messaging API 的兩個流程。匯入方式：n8n → Workflows → Import from File。

> 匯出檔已移除 LINE Channel Access Token、使用者 ID 與 n8n 內部識別碼。Token 改為讀取環境變數 `LINE_CHANNEL_ACCESS_TOKEN`，推播對象請填入自己的 LINE 使用者 ID。

## 1. LINE 對話機器人（`line-chatbot.json`）

```mermaid
flowchart LR
    U([LINE 使用者]) -- 傳送訊息 --> L[LINE Platform]
    L -- Webhook POST --> W[Webhook<br/>/line-webhook]
    W --> O[HTTP Request<br/>本機 Ollama<br/>/api/generate]
    O --> C[Code<br/>清除控制字元]
    C --> R[HTTP Request<br/>LINE Reply API]
    R --> L --> U
```

- LINE 收到訊息後呼叫 n8n 的 Webhook，n8n 把訊息文字送給本機 Ollama 模型產生回覆，再以 `replyToken` 回覆給使用者。
- **Code 節點的用途**：模型的輸出可能包含換行以外的控制字元，直接放進 LINE API 的 JSON 會造成格式錯誤、回覆失敗，所以先清除這些字元。
- n8n 跑在 Docker 中，以 `host.docker.internal` 連到主機上的 Ollama。

**接上 QueHelp 知識庫**：把「HTTP Request」節點改成呼叫 QueHelp 後端，回覆就會依據知識庫內容產生並附上來源：

| 欄位 | 值 |
|---|---|
| URL | `http://host.docker.internal:8000/api/chat` |
| Body | `{ "message": "{{ $json.body.events[0].message.text }}" }` |
| Code 節點取值 | `items[0].json.answer` |

（QueHelp 後端預設只監聽 127.0.0.1，從 Docker 連線時需以 `HOST=0.0.0.0 python main.py` 啟動。）

## 2. 新聞彙整推播（`news-digest-to-line.json`）

```mermaid
flowchart LR
    T[Schedule Trigger<br/>每 4 小時] --> A[RSS：台股／金融]
    T --> B[RSS：美股]
    T --> C[RSS：AI／國際趨勢]
    A --> LA[Limit 3]
    B --> LB[Limit 3]
    C --> LC[Limit 3]
    LA & LB & LC --> M[Merge] --> G[Aggregate<br/>合併成一筆] --> F[Code<br/>排版成訊息] --> P[HTTP Request<br/>LINE Push API]
```

- 以 Google News RSS 搜尋三組關鍵字，每組取最新 3 則，合併後排版成一則「今日新聞彙整」推播到 LINE。
- 先 Aggregate 成一筆再推播，一次只發一則訊息，避免 9 則新聞變成 9 則通知，也節省 LINE 免費方案的推播額度。
- 流程中另有「短網址」與「LLM 摘要（Ollama）」兩個實驗中的節點，尚未接入主流程。
