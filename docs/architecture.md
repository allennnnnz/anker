# 架構

目標是在保留 A210C 原本頁面、動畫與功能的前提下，用自訂螢保呈現可更新的資訊卡。第一個應用是 Codex／Claude 用量，底層設計則提供其他裝置功能共用。

## 已實作的裝置層

| 模組 | 職責 |
| --- | --- |
| `protocol.py` | JPEG 正規化、CRC16、上傳資訊封包 |
| `transport.py` | 找 USB 裝置、序列埠讀寫、回覆分段組合、允許指令清單 |
| `relay.py` | 與官方 App 的可選 WebSocket 中繼協調序列埠 |
| `device.py` | 版本、螢幕、槽位、傳圖、讀回、選圖、螢保開關等裝置指令 |
| `service.py` | 同一程序內的交易鎖、容量檢查、相同圖片去重、讀回驗證 |
| `api.py` | 本機 HTTP 介面、請求驗證、HTTP 錯誤映射 |
| `client.py` / `manager.py` | 程式用戶端、CLI、背景服務啟停 |

一次交易依序：協調占用 → 開序列埠 → 發指令並收回覆 → 驗證結果 → 關序列埠並釋放。官方 App 在前景或處理傳輸時可以拒絕讓出；此時回報忙碌，由呼叫端稍後重試。

HTTP API 是本專案新增的服務。官方 `47291` 中繼沒有圖片或裝置設定 API，圖片資料直接經 USB CDC 傳到硬體。

## 用量卡的上層規劃

以下尚未實作，不會在目前的啟動流程中執行。

### 1. 來源 adapters

每個來源負責取得自己的資料與登入狀態，輸出統一的 `UsageSnapshot`。Codex 可優先驗證本機 App Server 的 `account/rateLimits/read`；Claude 的來源需再確認適合實際帳號的介面，另行實作 adapter。

建議資料欄位：

```text
UsageSnapshot
  provider                 codex / claude / future provider
  observed_at              UTC timestamp
  windows[]
    id                     stable window identifier
    used_percent           number or null
    duration_seconds       number or null
    resets_at              UTC timestamp or null
  state                    available / stale / unavailable / login_required
```

未知值保留為 null，畫面呈現待連線或資料過期。時間窗長度採來源回傳值，不假設每個帳號都相同。登入憑證留在來源 adapter 所需的本機儲存，不放入 snapshot 或 repo。

### 2. 圖卡 renderer

只接收 snapshot，產生 320×240 RGB 圖片；不碰 USB 或登入。輸出經 JPEG 正規化與容量檢查後，再交給更新器。它可獨立預覽、測試或切換版型。

固定模板、GIF／影片限制、OpenUsage 參考與硬體更新策略詳見 [用量卡顯示設計](display-design.md)。

### 3. 更新器

負責來源輪詢、內容雜湊、最短寫入間隔、忙碌退避、USB 拔插後重試與狀態呈現。資料來源更新和實體寫圖分開設定頻率；內容沒變就略過寫入。

更新器與 HTTP 請求共用同一個 `DeviceService`，所有硬體操作依序進行。外部程序走本機 API，避免各自開序列埠。

### 4. 圖片槽位管理

裝置有 8 個槽位。現版保留所有既有圖片，滿了就拒絕上傳；尚不適合無限次持續刷新。

後續管理器只記錄目前本程式圖卡的 CRC16、內容 SHA-256 與交易進度，不保存用量圖歷史。正常狀態下裝置只留一張本程式的最新圖；有空位時更新採「傳新圖 → 選用並讀回比對 → 刪除可確認屬於本程式的舊圖」。舊圖只在切換過程短暫存在。沒有安全的暫用空位或無法確認歸屬時，先停止該次更新並保留既有內容；刪除目前圖片再上傳的單槽替換路徑尚待實機驗證。

CRC16 用於裝置協定，完整內容雜湊用於應用層身分與去重；不能把兩者視為同一種保證。程序中斷後需依本機紀錄與裝置狀態進行復原，不因查詢失敗就清除全部素材。

## 擴充其他裝置功能

新功能先確認指令與回應，再加入 `Device` 方法、服務層與可選 API 路由。測試應覆蓋封包與失敗行為，實機驗證另記錄版本範圍。

計時器、健康提醒、亮度等在官方程式中有對應指令，但目前未封裝或逐一驗證。任意增加原生選單頁面也尚未證實；不把素材傳輸能力當作可執行任意程式的入口。

## 實作順序

1. 已完成：USB SDK、單次螢保更新、本機 API、實機讀回驗證。
2. 下一步：受管理圖片槽位、可恢復更新交易、內容去重與刷新節流。
3. 再接：Codex／Claude adapters、用量卡 renderer。
4. 最後補：長時間執行、拔插恢復、自動啟動與其他裝置功能。
