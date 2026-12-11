# Anker A210C display SDK

以程式直接控制 Anker A210C 的自訂螢幕保護圖片，提供 Python SDK、CLI 與本機 HTTP API。已在 MCU `v0.0.0.3`、UI `ver0.1.0` 的 macOS 主機實機驗證傳圖、選圖與讀回。Linux USB CDC 路徑已實作，尚待 Linux 實機驗證。

![已驗證的測試卡](docs/assets/screen-test.png)

圖片中的百分比是早期測試資料。現在可在 macOS 從 OpenUsage、Linux 從 CodexBar CLI 讀取 Codex／Claude 的真實額度，按需更新黑底灰階用量卡。

## 目前能做什麼

- 依 VID/PID `291a:010c` 找到 A210C，透過 USB CDC、115200 baud 交換資料。
- 查詢韌體版本、螢幕設定、目前螢保與圖片槽位。
- 傳入 320×240 RGB baseline JPEG，選用後讀回比對完整圖片。
- 選用既有圖片、啟閉螢保。
- 相同圖片跳過重寫；8 個槽位全滿時回報忙碌，保留既有圖片。
- 從 macOS OpenUsage 或 Linux CodexBar CLI 讀取 Codex／Claude 的 Session、Weekly 剩餘比例，產生四列用量卡。
- 常駐更新器偵測數值與 USB 連線狀態；內容相同不寫入。更新後讀回驗證，再清理本機管理的舊卡。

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
.venv/bin/anker-autostart install   # 登入後自動執行 watcher；立即啟動
```

預覽、JPEG 和**最新一份**精簡資料存於 `~/Library/Application Support/AnkerDevice/usage-card/`。資料只有兩個 provider 的 Session／Weekly **剩餘百分比**、可用的重置時間、擷取時間與過期標記；不保存歷次用量。圖卡採黑底、灰色長條與大字。OpenUsage 沒有報告的項目顯示 `--`，不冒充 0%。多個同類 provider 帳號時先報錯，避免選錯帳號。

watcher 每 10 秒檢查 OpenUsage 本機資料及裝置連線，只有畫面內容變動或重新接上裝置且需要更新時才寫入 JPEG。來源沒有推送事件，因此這是短間隔輪詢；OpenUsage 自己的網路刷新頻率由 OpenUsage 決定。OpenUsage 未啟動時，Mac watcher 會嘗試啟動它。使用 `anker-autostart uninstall` 可移除登入常駐。官方管理 App 佔用 USB 時，watcher 會稍後重試。

## Linux 主機

在 Linux 上安裝 [CodexBar CLI](https://github.com/steipete/CodexBar/blob/main/Integrations/Linux/README.md) 並確認 `codexbar --json-only --format json --provider both` 同時回傳 Codex 與 Claude 的五小時及七天額度。此專案會讀 CLI JSON 的 `usedPercent`、`windowMinutes`，換算成剩餘比例；缺少任一額度時不覆蓋裝置上已有的卡片。登入憑證由 CodexBar／對應的 Codex、Claude 程式管理，本專案不儲存。

```sh
git clone https://github.com/allennnnnz/anker.git
cd anker
python3 -m venv .venv
.venv/bin/python -m pip install -e .
.venv/bin/anker-usage-card preview --source codexbar
.venv/bin/anker-autostart install
```

Linux watcher 預設每 60 秒讀取 CodexBar。請讓執行的使用者可存取 A210C 的 `/dev/ttyACM*` 或 `/dev/ttyUSB*`；不同發行版可能需要 `dialout` 群組或 udev 規則。Linux 的硬體通訊與自動啟動仍需在你的 Linux 主機上實測。`anker-autostart uninstall` 可停用服務。

兩台電腦各自監測資料來源；擴充塢接到哪台，就由哪台的 watcher 透過 USB 補上最新數值。擴充塢未接任何已設定的主機，或主機離線且來源沒有新資料時，螢幕保留最後一張圖，無法自行取得其他電腦的最新帳戶額度。

前景執行 API 可用 `.venv/bin/anker-api`；背景服務支援 `anker-service start|status|stop`。watcher 會在需要時啟動本機 API。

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

上傳 API 不會自動開啟螢保；啟閉由獨立操作決定。watcher 僅刪除它記錄為自己建立、且已不再選用的舊卡片。若 8 個槽位已滿，會停止該次上傳並保留原圖。

## 整體架構與下一步

顯示格式與刷新方式見 [用量卡顯示設計](docs/display-design.md)。

```mermaid
flowchart TD
    P[macOS OpenUsage / Linux CodexBar CLI] --> N[四項用量快照]
    N --> R[320×240 圖卡 renderer：已實作]
    R --> U[常駐更新器與受管理槽位清理]
    U --> A[本機 HTTP API]
    C[CLI / 其他本機程式] --> A[HTTP API：已實作]
    A --> S
    S --> D[Device 指令與 protocol：已實作]
    D --> T[USB CDC transport：已實作]
    T --> H[Anker A210C]
```

新增功能沿用相同 USB 通道，仍需各自的指令編碼與回應解析；目前驗證範圍是自訂螢保。

詳細設計見 [架構](docs/architecture.md)、[協定](docs/protocol.md)、[實機驗證](docs/hardware-validation.md)。

下一個功能的 [多功能顯示框架與 agent 通知設計](docs/plugin-framework.md) 記錄事件來源、顯示優先順序，以及需要先驗證的螢幕切換能力。

## Runtime 與測試

macOS 的 token、程序資訊及日誌預設放在 `~/Library/Application Support/AnkerDevice/`。可用 `ANKER_STATE_DIR` 指定其他目錄。備份與執行狀態不放進 Git。

```sh
.venv/bin/python -m unittest discover -s tests -v
```

離線測試涵蓋封包、分段回覆、錯誤 JPEG、禁止的韌體指令、槽位全滿、讀回不一致與 API 驗證。CI 不連接硬體。需實機的完整傳圖示範為 `examples/screen_test.py`，先執行 `preview`，再執行 `probe`、`upload` 或 `verify`；`restore` 會選回該次測試備份的原圖並移除測試卡。
