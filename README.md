# Anker A210C display SDK

以程式直接控制 Anker A210C 的自訂螢幕保護圖片，提供 Python SDK、CLI 與本機 HTTP API。已在 MCU `v0.0.0.3`、UI `ver0.1.0` 實機驗證傳圖、選圖與讀回；目前 USB 實作支援 macOS。

![已驗證的測試卡](docs/assets/screen-test.png)

圖片中的百分比是早期測試資料。現在可從本機 OpenUsage 產生 Codex／Claude 的單次真實用量卡；持續更新尚未實作。

## 目前能做什麼

- 依 VID/PID `291a:010c` 找到 A210C，透過 USB CDC、115200 baud 交換資料。
- 查詢韌體版本、螢幕設定、目前螢保與圖片槽位。
- 傳入 320×240 RGB baseline JPEG，選用後讀回比對完整圖片。
- 選用既有圖片、啟閉螢保。
- 相同圖片跳過重寫；8 個槽位全滿時回報忙碌，保留既有圖片。
- 從正在執行的 OpenUsage 讀取 Codex／Claude 的 Session、Weekly，產生四列用量卡預覽或單次上傳。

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

## Codex／Claude 用量卡

先開啟並登入 [OpenUsage](https://github.com/robinebers/openusage)，確認其中有 Codex 和 Claude 的 Session／Weekly 資料。此專案只讀它在 `127.0.0.1:6736/v1/limits` 提供的本機 JSON，不接觸登入憑證。

```sh
.venv/bin/anker-usage-card preview  # 只產生預覽，不操作裝置
.venv/bin/anker-usage-card upload   # 上傳當前四項用量並讀回驗證
```

預覽、JPEG 和**最新一份**精簡資料存於 `~/Library/Application Support/AnkerDevice/usage-card/`。資料只有兩個 provider 的 Session／Weekly 百分比、可用的重置時間、擷取時間與過期標記；不保存歷次用量。圖卡採黑底、灰色長條與大字。OpenUsage 沒有報告的項目顯示 `--`，不冒充 0%。多個同類 provider 帳號時先報錯，避免選錯帳號。

目前這是手動單次更新。每張不同圖片仍會佔用新的裝置槽位；在完成只留最新圖的自動輪替前，不要將 `upload` 設成排程。

前景執行 API 可用 `.venv/bin/anker-api`；背景服務支援 `anker-service start|status|stop`。本次提供的啟動器不會設定開機自動啟動。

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
| POST | `/v1/screensaver/select` | `{"crc16": 162}` |
| PUT | `/v1/screensaver/enabled` | `{"enabled": true}` |

全部路由使用本機 bearer token；CLI 會自動讀取 token。服務只綁定 loopback，裝置忙碌回 `409`，回應逾時回 `504`。

```sh
.venv/bin/anker-client read-image /tmp/anker-current.jpg
.venv/bin/anker-client upload tests/fixtures/screen-test.jpg
.venv/bin/anker-client select 162
.venv/bin/anker-client enable
```

上傳 API 不會自動開啟螢保；啟閉由獨立操作決定。不同圖片目前會占用新的槽位，持續刷新前還需完成受管理圖片的回收策略。

## 整體架構與下一步

顯示格式與刷新方式見 [用量卡顯示設計](docs/display-design.md)。

```mermaid
flowchart TD
    P[OpenUsage 本機用量讀取：已實作] --> N[四項用量快照：已實作]
    N --> R[320×240 圖卡 renderer：已實作]
    R --> U[更新器與槽位管理：規劃中]
    U --> S[DeviceService：已實作]
    C[CLI / 其他本機程式] --> A[HTTP API：已實作]
    A --> S
    S --> D[Device 指令與 protocol：已實作]
    D --> T[USB CDC transport：已實作]
    T --> H[Anker A210C]
```

下一步是只留最新圖的安全輪替與自動更新。新增功能沿用相同通道，仍需各自的指令編碼與回應解析；目前驗證範圍是自訂螢保。

詳細設計見 [架構](docs/architecture.md)、[協定](docs/protocol.md)、[實機驗證](docs/hardware-validation.md)。

## Runtime 與測試

macOS 的 token、程序資訊及日誌預設放在 `~/Library/Application Support/AnkerDevice/`。可用 `ANKER_STATE_DIR` 指定其他目錄。備份與執行狀態不放進 Git。

```sh
.venv/bin/python -m unittest discover -s tests -v
```

離線測試涵蓋封包、分段回覆、錯誤 JPEG、禁止的韌體指令、槽位全滿、讀回不一致與 API 驗證。CI 不連接硬體。需實機的完整傳圖示範為 `examples/screen_test.py`，先執行 `preview`，再執行 `probe`、`upload` 或 `verify`；`restore` 會選回該次測試備份的原圖並移除測試卡。
