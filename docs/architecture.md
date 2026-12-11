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

## 用量卡上層

macOS 從 OpenUsage 讀資料，Linux 從 CodexBar CLI 讀資料；兩端都轉成相同的四項快照，再由同一 renderer 與更新器處理。macOS 已完成實機自動更新，Linux 尚待實機驗證。

### 1. 來源 adapters

macOS 只讀 OpenUsage 的 `127.0.0.1:6736/v1/limits`。Linux 執行 CodexBar CLI 的 JSON 命令，依 `windowMinutes` 辨識 300 分鐘與 10080 分鐘額度，再把已用比例換算成剩餘比例。兩種 adapter 都不保存登入憑證。

建議資料欄位：

```text
UsageSnapshot
  providers.codex / providers.claude
    fetchedAt              UTC timestamp or null
    stale                  boolean
    session / weekly
      remainingPercent     number or null
      resetsAt             UTC timestamp or null
```

未知額度保留為 null，畫面顯示 `--`；不保存其他額度、歷史、帳號或登入憑證。OpenUsage 多帳號時目前明確報錯，避免默默選錯。最新快照存在本機 runtime，不提交到 repo。

### 2. 圖卡 renderer

已實作單次 renderer：只接收 snapshot，產生 320×240 RGB 圖片；不碰 USB 或登入。輸出經 JPEG 正規化與容量檢查後，可獨立預覽或經本機 API 上傳。

固定模板、GIF／影片限制、OpenUsage 參考與硬體更新策略詳見 [用量卡顯示設計](display-design.md)。

### 3. 更新器

watcher 每 10 秒（macOS）或 60 秒（Linux）重新讀來源並檢查 USB 連線。render 後的 JPEG CRC 與目前卡相同時不寫入；資料更新但畫面沒有變化也不寫入。裝置忙碌或拔除時於下一次輪詢重試。兩端可各自安裝登入常駐服務。

更新器走本機 API，由 `DeviceService` 將硬體交易依序執行，避免兩個程序同時開序列埠。

### 4. 圖片槽位管理

裝置有 8 個槽位。watcher 只記錄它自己上傳卡片的 CRC；新卡選用並讀回一致後，再刪除舊卡。原本的照片及其他未標記圖片不會刪除；滿了就拒絕上傳。

每台主機的 `managed.json` 只保存它自己建立的卡片 CRC，不保存歷史圖片。主機之間暫不共用這個紀錄，因此從一台切到另一台後，裝置可能暫留另一台建立的非目前卡片。沒有安全的暫用空位或無法確認歸屬時，先停止該次更新並保留既有內容。

CRC16 是裝置協定的選圖識別；上傳後還會讀回完整圖片比對。程序中斷後，watcher 依本機 `managed.json` 清理可確認屬於自己的舊卡，不因查詢失敗清除全部素材。

## 擴充其他裝置功能

新功能先確認指令與回應，再加入 `Device` 方法、服務層與可選 API 路由。測試應覆蓋封包與失敗行為，實機驗證另記錄版本範圍。

計時器、健康提醒、亮度等在官方程式中有對應指令，但目前未封裝或逐一驗證。任意增加原生選單頁面也尚未證實；不把素材傳輸能力當作可執行任意程式的入口。

## 驗證狀態

macOS 已驗證直接 USB 傳圖、選圖、讀回、舊卡刪除與登入常駐。Linux 資料解析和 USB 路徑已實作並通過無裝置測試；CodexBar CLI 安裝、帳戶權限與 Linux 實機傳圖仍待另一台主機驗證。
