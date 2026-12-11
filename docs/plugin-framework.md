# 多功能顯示框架：用量與 agent 通知

## 目前決定

- 擴充塢接在哪台電腦，就顯示該電腦的本機事件；Mac 與 Linux 不交換事件。
- 平常顯示 Codex／Claude Session、Weekly 的剩餘額度。
- 需要使用者授權或輸入時顯示通知，事件確認已處理後恢復用量卡。
- agent 回合完成通知顯示 60 秒，再恢復用量卡。
- 所有畫面由程式碼產生 320×240 JPEG，沒有 AI render。

## 唯一顯示控制器

目前 `usage_card.watch` 直接控制圖片。加入通知後必須改成只有 `DisplayController` 能選圖、傳圖與清理槽位；用量輪詢只更新資料，不再自行改動裝置。

```text
OpenUsage / CodexBar ── UsageSource ──┐
Codex hooks ─────────── AgentSource ──┼─> EventStore ─> DisplayController
Claude hooks ────────── AgentSource ──┤                    ├─> CardRenderer
其他通知來源 ─────────── EventSource ──┘                    └─> DeviceService / USB
```

來源插件輸出標準化事件；renderer 插件將選中的狀態畫成 JPEG。來源插件與 hook 不接觸 USB，避免互相覆蓋畫面或阻塞 agent 的授權提示。控制器完成去重、優先順序、超時、裝置重接後補顯、讀回驗證與圖片槽清理。

事件的最低欄位：`id`、`source`、`kind`、`session_id`、`title`、`created_at`、`state`。`kind` 為 `needs_action`、`completed` 或 `notice`；`state` 為 `active` 或 `resolved`。只儲存顯示需要的短標題、來源與 ID，不保存 prompt、工具參數、憑證或完整對話。

優先順序：`needs_action` > 一般通知 > `completed` > 用量卡。同時有多則待處理事件時顯示最新一則與剩餘筆數。相同事件 ID 只更新狀態，不重複跳出。完成通知 60 秒後過期。待處理事件在來源發出解除事件後清除；若來源沒有解除訊號，提供本機手動清除入口，避免永久卡住。

用量卡與當前通知卡各保留一個受管理槽位；切回用量卡先選已驗證的圖片，無需重新上傳。通知期間持續讀取最新額度，但不搶走通知畫面。任何換圖先傳入並讀回新圖，再清除已確認屬於本程式的舊圖。保留使用者原本照片。

## 事件來源

| 來源 | 可用事件 | 範圍與限制 |
| --- | --- | --- |
| Codex 本機 CLI／本機桌面任務 | `PermissionRequest`、`Stop`、`PostToolUse` 等 hooks | hook 只快速投遞事件，不更改授權決定；非受信任 hook 需在 Codex 內審核。雲端協調任務不能假設會執行本機 command hook。 |
| Claude Code 終端機、IDE、桌面 Code 分頁 | `PermissionRequest`、`Notification`、`Stop` 等 hooks | `Stop` 表示主 agent 回覆結束，不保證整個專案目標完成。授權提示可用 `PermissionRequest` 即時捕捉；通知 hook 可能延遲約六秒。 |
| Linux 桌面通知 | `org.freedesktop.Notifications` 的通知事件 | 可作非 hook 來源的補充，需依桌面環境實測並用來源 allowlist 避免所有系統通知洗版。 |
| macOS 其他 App 通知 | 各 App 官方 hook／API | Apple 公開的 `UNUserNotificationCenter` 只能讀本 App 已送出的通知；沒有已確認可穩定監看所有其他 App 通知的公開入口。不要把私有通知資料庫當成核心依賴。 |

對於 agent 自己在回覆裡提出的普通問題，沒有通用的「需要你決定」事件。第一版將它視為「回覆完成，請查看」，不以文字猜測是否授權；有正式授權事件才標記 `needs_action`。

## 裝置顯示限制與驗收

目前已驗證的是更新並選用自訂螢保 JPEG；它會在裝置進入螢保時顯示。尚未驗證任何指令能把正在顯示其他內建頁面的螢幕立即切到螢保。第一個硬體驗收是分別在螢保已顯示、以及裝置正顯示內建頁面時送測試通知，記錄是否立刻可見。若後者不會立即可見，第一版須清楚標示這個限制，再研究安全的顯示切換指令。

## 實作順序

1. 抽出 `DisplayController`、事件模型與本機事件入口；讓現有用量功能成為第一個資料插件。驗證更新器不會蓋掉通知。
2. 加入固定黑底灰階通知卡與手動測試事件，實機驗證顯示、60 秒回復及插拔後恢復。
3. 加入 Codex、Claude Code hooks；保留現有 Codex `notify` 設定，hook 僅投遞事件。驗證授權解除、完成、重複事件與程序重啟。
4. 在 Linux 實機驗證 USB、CodexBar CLI、hooks 與選用的桌面通知來源。

## 參考

- [Codex hooks](https://learn.chatgpt.com/docs/hooks)
- [Codex notifications](https://learn.chatgpt.com/docs/config-file/config-advanced)
- [Claude Code hooks](https://code.claude.com/docs/en/hooks)
- [Apple User Notifications](https://developer.apple.com/documentation/usernotifications/unusernotificationcenter)
- [Desktop Notifications Specification](https://xdg.pages.freedesktop.org/xdg-specs/notification/latest/protocol.html)
