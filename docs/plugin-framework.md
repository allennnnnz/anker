# 多功能顯示框架：用量與 agent 通知

## 目前決定

- 擴充塢接在哪台電腦，就顯示該電腦的本機事件；Mac 與 Linux 不交換事件。
- 平常顯示 Codex／Claude Session、Weekly 的剩餘額度。
- 需要使用者授權或輸入時顯示通知，事件確認已處理後恢復用量卡。
- agent 回合完成通知顯示 60 秒，再恢復用量卡。
- 所有畫面由程式碼產生 320×240 JPEG，沒有 AI render。

## 唯一顯示控制器

現在由 `anker.display` 的 `DisplayController` 統一選圖、傳圖與清理槽位；登入常駐已從舊的 `usage_card.watch` 切換過來。用量輪詢只更新資料，不再自行蓋掉通知。舊的 `usage_card upload` 保留為手動工具，不用來驅動常駐顯示。

```text
OpenUsage / CodexBar ── UsageSource ──┐
Codex hooks / JSONL ─── AgentSource ──┼─> EventStore ─> DisplayController
Claude hooks ────────── AgentSource ──┤                    ├─> CardRenderer
其他通知來源 ─────────── EventSource ──┘                    └─> DeviceService / USB
```

來源插件輸出標準化事件；renderer 將選中的狀態畫成 JPEG。來源插件與 hook 不接觸 USB，避免互相覆蓋畫面或阻塞 agent 的授權提示。控制器完成去重、優先順序、超時、裝置重接後補顯、讀回驗證與圖片槽清理。事件暫存於本機 SQLite，完成通知滿 60 秒便刪除；沒有用量或通知歷史圖庫。

事件的最低欄位：`id`、`source`、`kind`、`session`、`title`、`project`、`created`、`state`。`kind` 為 `needs_action`、`completed` 或 `notice`。只儲存顯示需要的摘要、專案名稱、來源與 ID，不保存完整 prompt、工具參數、憑證或完整對話。hook 以最後回覆的前兩個有內容的行產生最多 300 字的完成摘要；已確認的通知版面在上方顯示執行者與狀態，其餘空間用大字每頁顯示最多五行內容。較長的摘要依序翻頁，最後停在末頁，頁碼放在狀態旁，不再於第五行直接截斷或無限循環寫入。

優先順序：`needs_action` > 一般通知 > `completed` > 用量卡。同時有多則待處理事件時先顯示最新一則。完成通知 60 秒後過期。待處理事件在來源發出解除事件後清除；若來源沒有解除訊號，可用本機 `anker-event resolve` 手動清除。

用量卡與當前通知卡各保留一個受管理槽位；有足夠空間時切回用量卡先選已驗證的圖片，無需重新上傳。通知期間持續讀取最新額度，但不搶走通知畫面。有空槽時先傳入並讀回新圖，再清除已確認屬於本程式的舊圖。A210C 實機在回報七張圖片時也可能拒絕第八張；控制器會記住實際上限，必要時先選到另一張已知圖片、刪除自己管理的舊圖，再上傳新圖。外部圖片只可作切換目標，不會被刪除；若沒有安全切換目標或可刪的受管理圖，就保留現有畫面並回報容量不足。失敗時暫緩下一次嘗試，避免每兩秒反覆對裝置下指令。

控制器保留已知可選的外部圖片作為備援。每次傳圖前在本機記錄待完成的圖片和 SHA-256，重啟或傳輸中斷後會先讀回驗證。確認內容後才把圖片納入管理清單，讓後續清理能辨認它。

## 事件來源

| 來源 | 可用事件 | 範圍與限制 |
| --- | --- | --- |
| Codex 本機 CLI／本機桌面任務 | `PermissionRequest`、`Stop`、`PostToolUse` 等 hooks | hook 只快速投遞事件，不更改授權決定；非受信任 hook 需在 Codex 內審核。雲端協調任務不能假設會執行本機 command hook。 |
| Claude Code 終端機、IDE、桌面 Code 分頁 | `PermissionRequest`、`Notification`、`Stop` 等 hooks | `Stop` 表示主 agent 回覆結束，不保證整個專案目標完成。授權提示可用 `PermissionRequest` 即時捕捉；通知 hook 可能延遲約六秒。 |
| Linux 桌面通知 | `org.freedesktop.Notifications` 的通知事件 | 可作非 hook 來源的補充，需依桌面環境實測並用來源 allowlist 避免所有系統通知洗版。 |
| macOS 其他 App 通知 | 各 App 官方 hook／API | Apple 公開的 `UNUserNotificationCenter` 只能讀本 App 已送出的通知；沒有已確認可穩定監看所有其他 App 通知的公開入口。不要把私有通知資料庫當成核心依賴。 |

Claude Code 的 `AskUserQuestion`、`ExitPlanMode` 可由 `PreToolUse` 及時標記待處理。對於 agent 自己在普通回覆裡提出的問題，沒有跨來源通用的「需要你決定」事件；第一版將它視為「回覆完成，請查看」，不以文字猜測是否授權。

## AgentTally 的參考做法

有兩個同名專案：[桌面小螢幕版 AgentTally](https://github.com/ibrahim-dogan/agent-tally) 用 Claude Code hooks 把 JSON 送到本機 HTTP bridge，並在 host 端維持每個 session 的 `working`、`waiting`、`done` 狀態；它也辨識 `AskUserQuestion` 和 `ExitPlanMode`。Codex CLI 在該專案只用 `notify` 回報完成，授權狀態尚未驗證。它的 ESP32 韌體可直接畫畫面與接收觸控；A210C 目前只驗證完整 JPEG 螢保更新，因此不能直接複製觸控確認與動畫效果。

[桌面儀表板版 AgentTally](https://github.com/kasuken/AgentTally) 則尾讀本機 Claude／Codex JSONL session log；Codex parser 辨識 `exec_approval_request`、`request_user_input`、`elicitation_request` 和 `task_complete` 等事件，並在新記錄後約每 1.2 秒更新。這能補足 hooks 以外的本機任務，但 log 格式是非穩定介面。本專案已加入可用 `ANKER_CODEX_LOGS=0` 停用的 Codex 日誌來源，與 hook 使用相同的 session 事件 ID 去重；Claude 仍以正式 hooks 為主。

## 裝置顯示限制與驗收

目前已驗證的是更新並選用自訂螢保 JPEG；它會在裝置進入螢保時顯示。通知版面經 A210C 實機調整並得到使用者確認。尚未驗證任何指令能把正在顯示其他內建頁面的螢幕立即切到螢保；目前通知只保證在螢保畫面可見。

## 實作順序

1. 已完成：`DisplayController`、事件模型、`anker-event` 本機入口、用量與通知 renderer；Mac 上已驗證完成通知上傳與讀回。
2. 已完成：Codex／Claude Code hook 安裝器與事件 adapter；Mac 上已安裝，仍需 Codex 對本機 hook 的審核信任，以及真實 agent 事件驗證。
3. 已驗證：Mac 實機在 60 秒後選回用量卡，通知卡被清理，下一次額度更新仍可正常上傳。
4. 已驗證：Mac 實機待處理測試通知可保持顯示，手動解除後選回用量卡並清理通知卡。
5. 已加入：可選的 Codex 本機 JSONL 增量掃描；合成日誌測試通過，真實日誌事件仍需驗證。
6. 待驗證：真實 agent 授權事件、USB 插拔恢復，以及 Linux USB、CodexBar CLI 與 hooks。後續可加入 Linux 桌面通知來源。

## 參考

- [Codex hooks](https://learn.chatgpt.com/docs/hooks)
- [Codex notifications](https://learn.chatgpt.com/docs/config-file/config-advanced)
- [Claude Code hooks](https://code.claude.com/docs/en/hooks)
- [Apple User Notifications](https://developer.apple.com/documentation/usernotifications/unusernotificationcenter)
- [Desktop Notifications Specification](https://xdg.pages.freedesktop.org/xdg-specs/notification/latest/protocol.html)
