# A210C 協定筆記

依據官方 Anker Dock Manager 1.1.7 與 MCU `v0.0.0.3`／UI `ver0.1.0` 的實測。通道為 USB CDC，VID `0x291a`、PID `0x010c`，baud rate `115200`。

## 已實測指令

| Request | Response | 用途 |
| --- | --- | --- |
| `02 30` | `0A 30`，18 bytes | MCU、UI 版本各 8 bytes ASCII |
| `02 16` | `0A 16`，7 bytes | index 2 亮度、3 鎖屏時間、4 語言、5 螢保開關 |
| `02 18` | `0A 18`，5 bytes | slot + CRC16 big-endian |
| `02 1C` | `0A 1C`，8 bytes | enabled、count、slot、bitmap、interval u16BE |
| `02 20 …` | `0A 20 00` | 圖片上傳資訊；接受後才能送圖 |
| `02 21 …` | 最後 `0A 21 10 …`，13 bytes | u32BE 序號與最多 55 bytes 圖片資料 |
| `02 19 HH LL` | 無專用回覆 | 按 CRC16 選圖，再用 `02 18` 查驗 |
| `02 1F 00/01` | 以 `02 16` 查驗 | 螢保關／開 |
| `03 65` 補零到 64 bytes | `0B 65 00` | 讀回握手 |
| `02 65` 補零到 64 bytes | `0A 65 status size:u32BE totalPkts:u32BE` | 查圖片資訊 |
| `02 65 01 seq:u32BE` 補零到 64 bytes | `0A 65 status seq:u32BE payload` | 每包最多讀 57 bytes |

序列埠的一次 read 不保證是一個完整封包，transport 會保留未消耗資料並拼接分段回覆。

## 上傳資訊

`02 20` 封包共 32 bytes，沿用官方 TLV 格式，包含圖片長度、55-byte 分包大小、包數與 CRC16。使用 `protocol.upload_info()` 編碼，收到接受回覆後才依序傳送 `02 21` 資料包。

圖片規格為 320×240 RGB baseline JPEG，正規化後最多 65,520 bytes。順序為 SOI、SOF0、DQT、DHT、SOS 及後續壓縮資料；APP metadata 不傳入裝置。

CRC16 為 CCITT、初值 `0xffff`，等同 `binascii.crc_hqx(image, 0xffff)`。裝置以 0 表示無目前圖片，編碼器拒絕產生使用保留 CRC 的傳輸。

## 已找到但未獨立實測

| Request | 官方程式用途 |
| --- | --- |
| `02 1A HH LL` | 按 CRC 刪除圖片；測試工具的還原流程使用此指令 |
| `02 12 …` | 亮度 |
| `02 11 …` | 鎖屏時間 |
| `02 10 …` | 語言 |
| `02 0A …` | 顯示器拓展計時動畫開／關 |

番茄鐘、健康提醒、主機與連接埠資料也有各自指令，尚未納入現版 SDK。

## 與韌體更新的界線

官方 `applyThemeSkinFlash → updateFlashCdc` 是整包 Flash OTA，會擦寫素材並重啟裝置。它與一般螢保圖片上傳是不同流程。此 SDK 的指令清單不包含 Flash／MCU OTA、裝置重置或全部圖片清除。

## 來源

- [官方 A210C 使用指南](https://support.anker.com/s/articlemanual?pn=A210C)
- [官方控制頁](https://ankerdockmanager.anker.com/dashboard)
- [官方 Dock Manager 下載](https://service.anker.com/article-description/Anker-Dock-Manager-Download)

repo 僅包含自行封裝的通訊程式與生成的測試圖片，不附帶官方 App 或韌體檔案。
