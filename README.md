# Anker A210C display SDK

以程式直接控制 Anker A210C 的自訂螢幕保護圖片，提供 Python SDK、CLI 與本機 HTTP API。已在 MCU `v0.0.0.3`、UI `ver0.1.0` 的 macOS 主機實機驗證傳圖、選圖與讀回。Linux USB CDC 路徑已實作，尚待 Linux 實機驗證。

![已驗證的測試卡](docs/assets/screen-test.png)

圖片中的百分比是早期測試資料。現在可在 macOS 從 OpenUsage、Linux 從 CodexBar CLI 讀取 Codex／Claude 的真實額度，按需更新黑底灰階用量卡。

## 目前能做什麼

- 依 VID/PID `291a:010c` 找到 A210C，透過 USB CDC、115200 baud 交換資料。
- 查詢韌體版本、螢幕設定、目前螢保與圖片槽位。
- 傳入 320×240 RGB baseline JPEG，選用後讀回比對完整圖片。
- 選用既有圖片、啟閉螢保。
- 相同圖片跳過重寫；8 個槽位全滿時先安全地替換本程式管理的舊圖，保留其他圖片。若找不到可替換的受管理圖，會保留現有畫面並回報原因。
- 從 macOS OpenUsage 或 Linux CodexBar CLI 讀取 Codex／Claude 的 Session、Weekly 剩餘比例，產生四列用量卡。
- 單一顯示控制器在用量卡與 agent 通知間切換；完成提示顯示 60 秒，待處理提示直到事件解除。內容相同不寫入，換圖後讀回驗證。

官方 App 不必常駐。它正在使用序列埠時，SDK 會先透過官方本機中繼協調；收到忙碌回覆就停止該次交易。HTTP API 與中繼是兩個不同介面：本專案 API 為 `127.0.0.1:38471`，官方 `47291` WebSocket 只處理連線占用協調。

## 安裝與啟動

```sh
git clone https://github.com/allennnnnz/anker.git
cd anker
python3 -m venv .venv
.venv/bin/python -m pip install -e .
.venv/bin/anker-service start
.venv/bin/anker-client status
```

## Codex／Claude 用量卡：macOS

先開啟並登入 [OpenUsage](https://github.com/robinebers/openusage)，確認其中有 Codex 和 Claude 的 Session／Weekly 資料。此專案只讀它在 `127.0.0.1:6736/v1/limits` 提供的本機 JSON，不接觸登入憑證。

```sh
.venv/bin/anker-usage-card preview  # 只產生預覽，不操作裝置
.venv/bin/anker-usage-card upload   # 上傳當前四項用量並讀回驗證
.venv/bin/anker-autostart install   # 登入後自動執行顯示控制器；立即啟動
.venv/bin/anker-agent-hooks install # 將 Codex／Claude Code 本機事件接入控制器
```

預覽、JPEG 和**最新一份**精簡資料存於 `~/Library/Application Support/AnkerDevice/usage-card/`。資料只有兩個 provider 的 Session／Weekly **剩餘百分比**、可用的重置時間、擷取時間與過期標記；不保存歷次用量。圖卡採黑底、灰色長條與大字。OpenUsage 沒有報告的項目顯示 `--`，不冒充 0%。多個同類 provider 帳號時先報錯，避免選錯帳號。

顯示控制器每 10 秒檢查 OpenUsage 本機資料，約每 2 秒檢查通知與裝置連線。用量來源沒有推送事件，因此這是短間隔輪詢；OpenUsage 自己的網路刷新頻率由 OpenUsage 決定。OpenUsage 未啟動時，Mac 服務會嘗試啟動它。`anker-autostart uninstall` 可移除登入常駐；`anker-agent-hooks uninstall` 只移除本專案寫入的 hooks。官方管理 App 佔用 USB 時，控制器會稍後重試。

Codex 的本機非受管 hook 需在 Codex 內審核信任後才會執行，請到 Codex 的 `/hooks` 或桌面版 Settings → Hooks 檢查；安裝器不更動現有的 `notify`。Cloud 協調的任務不保證執行本機 command hook。本專案的 hook 僅投遞事件，不代替你核准任何工具使用。

可手動驗證通知卡：

```sh
.venv/bin/anker-event send --source codex --session demo --kind completed --title 'Fixed login validation'
.venv/bin/anker-event status
.venv/bin/anker-event send --source claude --session review --kind needs_action --title 'Review the plan'
.venv/bin/anker-event resolve --source claude --session review
```

完成通知 60 秒後返回用量卡。待處理通知在 hook 偵測到 agent 繼續工作、使用者回覆或你手動 `resolve` 後返回用量卡。通知卡保留已確認的大字版面：上方顯示來源與狀態，其餘空間每頁顯示最多五行執行內容；長文字約每 10 秒翻到下一頁，最後停在末頁，不會無限循環重寫圖片。頁碼會出現在狀態旁。完成摘要最多擷取 300 字。圖卡由程式碼繪製；目前從 Codex／Claude Code 的本機 hooks 收事件，另以 Codex 本機 JSONL 日誌補捉部分事件。日誌格式可能變動；可設 `ANKER_CODEX_LOGS=0` 停用這個來源。一般 Claude 聊天、macOS 所有 App 通知與 Codex 雲端任務尚未接入。A210C 的通知會在自訂螢保畫面顯示，不會強制切離原生狀態頁。

## Linux 主機

在 Linux 上安裝 [CodexBar CLI](https://github.com/steipete/CodexBar/blob/main/Integrations/Linux/README.md) 並確認 `codexbar --json-only --format json --provider both` 同時回傳 Codex 與 Claude 的五小時及七天額度。此專案會讀 CLI JSON 的 `usedPercent`、`windowMinutes`，換算成剩餘比例；缺少任一額度時不覆蓋裝置上已有的卡片。登入憑證由 CodexBar／對應的 Codex、Claude 程式管理，本專案不儲存。

```sh
git clone https://github.com/allennnnnz/anker.git
cd anker
python3 -m venv .venv
.venv/bin/python -m pip install -e .
.venv/bin/anker-usage-card preview --source codexbar
.venv/bin/anker-autostart install
.venv/bin/anker-agent-hooks install
```

Linux 控制器預設每 60 秒讀取 CodexBar。請讓執行的使用者可存取 A210C 的 `/dev/ttyACM*` 或 `/dev/ttyUSB*`；不同發行版可能需要 `dialout` 群組或 udev 規則。Linux 的硬體通訊、hooks 與自動啟動仍需在你的 Linux 主機上實測。`anker-autostart uninstall` 可停用服務。

兩台電腦各自監測資料來源與本機 agent 事件；擴充塢接到哪台，就顯示哪台的用量與通知。擴充塢未接任何已設定的主機，或主機離線且來源沒有新資料時，螢幕保留最後一張圖，無法自行取得新資訊。

前景執行 API 可用 `.venv/bin/anker-api`；背景服務支援 `anker-service start|status|stop`。顯示控制器會在需要時啟動本機 API。

若官方管理 App 回報忙碌，先結束它的裝置管理連線，再重試。資料傳輸本身完全由程式執行。

## 用 SDK 操作

```python
from anker import connect

with connect() as device:
    print(device.probe())
    jpeg = device.read_image()
```

上層程式建議使用有交易鎖、槽位檢查和完整讀回驗證的服務：

```python
from pathlib import Path
from anker.service import DeviceService

service = DeviceService()
result = service.put_image(Path("card.jpg").read_bytes())
print(result["verified"])
```

HTTP 與未來的更新器應共用同一個服務實例，讓硬體交易依序執行。其他程序可透過本機 API 呼叫它。

## 本機 API

| Method | Route | 功能 |
| --- | --- | --- |
| GET | `/v1/health` | 服務狀態，不存取 USB |
| GET | `/v1/device` | 版本、螢幕與螢保狀態 |
| GET | `/v1/screensaver` | 螢保、目前 CRC、槽位資訊 |
| GET | `/v1/screensaver/image` | 讀回目前 JPEG |
| PUT | `/v1/screensaver/image` | 傳圖、選用、讀回比對 |
| DELETE | `/v1/screensaver/image` | 刪除指定非目前選用的 CRC：`{"crc16": 162}` |
| POST | `/v1/screensaver/select` | `{"crc16": 162}` |
| PUT | `/v1/screensaver/enabled` | `{"enabled": true}` |

全部路由使用本機 bearer token；CLI 會自動讀取 token。服務只綁定 loopback，裝置忙碌回 `409`，回應逾時回 `504`。

```sh
.venv/bin/anker-client read-image /tmp/anker-current.jpg
.venv/bin/anker-client upload tests/fixtures/screen-test.jpg
.venv/bin/anker-client select 162
.venv/bin/anker-client enable
```

上傳 API 不會自動開啟螢保；啟閉由獨立操作決定。顯示控制器僅刪除它記錄為自己建立的舊卡片。滿槽時，控制器先選到另一張已知圖片，刪除自己先前選用的圖，再上傳新圖；因此通知翻頁不會逐頁佔滿槽位。若裝置的八張圖片都不是本程式能安全替換的圖，控制器會保留現有畫面並回報容量不足，不會刪除其他圖片。

A210C 實測在回報 `7/8` 張時也可能拒絕上傳。控制器會記住這台裝置可用的上限，改成先刪除自己的舊圖再傳新圖。相同 JPEG 不重寫；長通知每頁最多寫入一次，停在最後一頁。圖片由裝置的螢保槽保存，程式透過 USB 傳 JPEG、以 CRC16 選圖或刪圖。廠商沒有公開此型號圖片儲存晶片與額定擦寫壽命，因此本專案避免把它當作高刷新率顯示器使用。

## 整體架構與下一步

顯示格式與刷新方式見 [用量卡顯示設計](docs/display-design.md)。

```mermaid
flowchart TD
    P[macOS OpenUsage / Linux CodexBar CLI] --> N[用量資料插件]
    H[Codex / Claude 本機 hooks] --> E[事件儲存]
    L[Codex 本機 JSONL 日誌] --> E
    N --> U[DisplayController]
    E --> U
    U --> R[用量 / 通知 JPEG renderer]
    R --> A[本機 HTTP API]
    C[CLI / 其他本機程式] --> A[HTTP API：已實作]
    A --> S
    S --> D[Device 指令與 protocol：已實作]
    D --> T[USB CDC transport：已實作]
    T --> DCK[Anker A210C]
```

新增功能沿用相同 USB 通道，仍需各自的指令編碼與回應解析；目前驗證範圍是自訂螢保。

詳細設計見 [架構](docs/architecture.md)、[協定](docs/protocol.md)、[實機驗證](docs/hardware-validation.md)。

[多功能顯示框架與 agent 通知](docs/plugin-framework.md) 記錄事件來源、顯示優先順序、AgentTally 的參考做法與剩餘限制。

## Runtime 與測試

macOS 的 token、程序資訊及日誌預設放在 `~/Library/Application Support/AnkerDevice/`。可用 `ANKER_STATE_DIR` 指定其他目錄。備份與執行狀態不放進 Git。

```sh
.venv/bin/python -m unittest discover -s tests -v
```

離線測試涵蓋封包、分段回覆、錯誤 JPEG、禁止的韌體指令、槽位全滿、讀回不一致與 API 驗證。CI 不連接硬體。需實機的完整傳圖示範為 `examples/screen_test.py`，先執行 `preview`，再執行 `probe`、`upload` 或 `verify`；`restore` 會選回該次測試備份的原圖並移除測試卡。
