# RSDV Gateway — AES-GCM 軟體加密網關（PS 端）

本專案使用 **AMD Kria KV260 的 Linux／ARM（PS）端**作為 API Gateway，透過 Python、FastAPI 與 AES-128-GCM，實作 Sender（TX）→ Gateway → Receiver（RX）的應用層資料轉送系統。支援 **明文模式**與 **AES-GCM 加密模式**，並透過外掛（Plugin）執行訊息處理及加法運算。

> 本 README 僅介紹 **Python 軟體 Gateway／Device Node** 的開發成果與測試。FPGA／PL 的 HLS IP、Vivado 設計、Bitstream 與硬體模擬不屬於此處的實作範圍。

## 1. 系統架構

```text
Sender (TX)  <--HTTP API-->  Gateway (KV260 / Linux PS)  <--HTTP API-->  Receiver (RX)
     |                              |                             |
  建立指令                  設備管理、驗證、轉送              解密、呼叫 Plugin
  顯示結果                    解密／重新加密                  回傳執行結果
```

**AES-GCM 模式資料流：**

1. Sender 將 JSON 指令加密後傳送至 Gateway。
2. Gateway 驗證並解密請求，讀取 `target`、`action`、`parameters` 等欄位。
3. Gateway 依設備設定重新加密並轉送至指定 Receiver。
4. Receiver 驗證並解密請求，執行對應 Plugin，將結果加密回傳。
5. Gateway 驗證並解密回應，再重新加密回傳 Sender；Sender 解密並顯示結果。

**明文模式：** 使用相同的 API 轉送與 Plugin 處理流程，但不進行 AES-GCM 加解密。系統屬於**逐跳（Hop-by-Hop）應用層加密**，不是 TX 與 RX 之間的端對端加密；Gateway 處理路由時會取得明文。

## 2. 主要功能

- **設備管理：** 設定／保存目標設備名稱、IP、Port 與 API 路徑，支援啟動時沿用、修改或建立設定。
- **傳輸模式切換：** 支援明文 JSON 與 AES-128-GCM 加密封裝。
- **金鑰設定：** Gateway 在 AES-GCM 模式啟動時產生新的 128-bit 金鑰；Device Node 可輸入金鑰或使用先前保存的金鑰。Gateway 重新啟動後須更新節點金鑰。
- **雙向回傳保護：** 加密模式不僅保護請求，也保護 Receiver → Gateway → Sender 的回應資料。
- **Plugin 外掛：** `message`（文字轉大寫）、`calculator`（兩數加總）。
- **完整性驗證：** 密文或認證資料遭修改、或使用錯誤金鑰時，AES-GCM 驗證失敗，請求不會正常執行。

### 主要 API

| 用途 | 明文模式 | AES-GCM 模式 |
|---|---|---|
| Sender → Gateway | `POST /transfer` | `POST /transfer_encrypted` |
| Gateway → Receiver | `POST /api/receive` | `POST /api/receive_encrypted` |

另提供設備與可用功能查詢 API（例如 `/devices`、`/capabilities/{target}`）；加密模式下 HTTP 路徑及標頭仍可能可見，應用層 JSON 指令內容以密文封裝。

## 3. 開發與測試環境

| 項目 | 使用環境 |
|---|---|
| Gateway | AMD Kria KV260、Ubuntu Linux（ARM／PS）；另使用 Ubuntu VM 測試 |
| Receiver | Raspberry Pi；另使用 Ubuntu VM 測試 |
| 虛擬化 | VirtualBox 雙 VM |
| 主要套件 | Python 3、FastAPI、Uvicorn、HTTPX、cryptography |
| 封包觀察 | tcpdump |

範例網路（請依實際環境調整）：

| 角色 | 測試 IP | Port |
|---|---|---|
| Gateway（VM1） | `192.168.56.101` | `8000` |
| Receiver（VM2） | `192.168.56.102` | `8080` |

## 4. 安裝與啟動

以下以 Ubuntu 為例；請在各自的 Gateway 與 Device Node 目錄執行。實際檔案位置以下載的專案內容為準。

```bash
cd ~/RSDV_Gateway
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

若專案沒有 `requirements.txt`，可安裝主要依賴：

```bash
python -m pip install fastapi uvicorn httpx cryptography
```

**Gateway：**

```bash
python main.py
```

依終端機提示選擇明文／AES-GCM 模式、設定或沿用設備列表，確認 Gateway 監聽 Port（預設 `8000`）。使用 AES-GCM 時，記下啟動後顯示的新金鑰，供 Device Node 輸入。

**Receiver：** 在接收端設備執行：

```bash
python device_node.py
```

選擇接收模式、名稱（例如 `pi1`）、Port（預設 `8080`）及所需外掛。若使用加密模式，輸入與 Gateway 相同的金鑰。

**Sender：** 另開終端機執行：

```bash
python device_node.py
```

選擇傳送模式、Gateway IP／Port、目標設備、Plugin 動作及參數。**Sender、Gateway、Receiver 必須使用相同的傳輸模式，且 AES-GCM 模式的金鑰設定必須一致。**

> 建議先確認兩端網路可互通、Receiver 可被 Gateway 查詢，再執行功能測試。若使用範例 IP，請先用 `ip a`、`ping` 及 `curl` 檢查實際網路配置。

## 5. 功能操作範例

### 文字轉換

- Plugin：`message`
- 動作：`send_message`
- 輸入：`hello`
- 預期輸出：`HELLO`

### 加法計算

- Plugin：`calculator`
- 動作：`calculate_sum`
- 輸入：`a = 10`、`b = 20`
- 預期結果：`sum = 30`

應用層 JSON 指令範例：

```json
{
  "source": "kv260",
  "target": "pi1",
  "action": "send_message",
  "parameters": {"message": "hello"}
}
```

在 AES-GCM 模式下，上述指令會先加密後再傳送；可觀察到如 `nonce`、`ciphertext` 等封裝欄位，而非直接讀到原始指令。

## 6. 測試項目與結果

| 測試 | 測試方法 | 觀察結果 |
|---|---|---|
| 明文模式 | Sender 傳送文字／計算請求並抓包 | HTTP 本文可直接閱讀 JSON 與結果 |
| AES-GCM 模式 | 相同請求改用加密模式並抓包 | HTTP 本文顯示加密封裝欄位，原始指令不可直接讀取 |
| Sender 金鑰錯誤 | Sender 使用與 Gateway 不同的金鑰 | Gateway 拒絕請求，顯示加密驗證失敗（HTTP 400） |
| Receiver 金鑰錯誤 | Receiver 使用錯誤金鑰 | 無法正常完成 Receiver 回應；Gateway 回報下游錯誤（曾觀察 HTTP 502） |
| 密文篡改 | 在測試 Proxy 中翻轉 `ciphertext` 的一個位元再轉送 | Gateway 驗證失敗並拒絕處理（HTTP 400） |

**封包觀察指令：**

Sender 與 Gateway 位於同台 Ubuntu VM，使用 loopback：

```bash
sudo tcpdump -i lo -nn -s 0 -A -l 'tcp port 8000'
```

Gateway 與 Receiver 位於不同 VM，使用實際介面（例：`enp0s8`）：

```bash
sudo tcpdump -i enp0s8 -nn -s 0 -A -l \
  'host 192.168.56.101 and host 192.168.56.102 and tcp port 8080'
```

在 KV260／Raspberry Pi 實機環境，請將介面和 IP 改為實際使用值。`tcpdump` 可證明 API 請求傳輸格式及資料封裝情況，但**無法單靠看不到明文就證明密碼演算法實作正確**；應搭配成功解密、錯誤金鑰及密文篡改測試。

## 7. 已知限制

1. **軟體實作：** AES-GCM 由 Python 加密函式庫於 Linux／PS 執行，尚未呼叫 FPGA／PL 加密 IP。
2. **逐跳加密：** Gateway 需要解密請求以執行路由與資料轉送；不等同於 Sender 與 Receiver 之間的端對端加密。
3. **金鑰分配：** 測試採人工輸入／共享金鑰，尚非正式的自動化安全金鑰交換系統。正式部署應另行考慮金鑰保管、身分驗證及 HTTPS／TLS。
4. **Metadata 可見：** 使用 HTTP 時，即使 JSON 指令以 AES-GCM 加密，IP、Port、HTTP API 路徑與部分標頭仍可能被觀察到。

## 8. 專題範圍與分工

本 README 對應的 **PS／軟體部分**包括：

- API Gateway 路由與設備管理
- Sender／Receiver 程式開發
- AES-GCM 軟體加解密及模式切換
- TX → Gateway → RX 完整通訊與回傳測試
- tcpdump 抓包、錯誤金鑰與密文篡改測試

FPGA AES-GCM IP、Vivado、Bitstream 與硬體模擬屬於另一個獨立工作範圍，詳細內容參考：[KV260_AES_GCM](https://github.com/CWT0611/KV260_AES_GCM)。

## 9. 相關資源

- [RSDV Gateway 原始碼](https://github.com/Ling024-tw/RSDV_Gateway)
- [FPGA AES-GCM 專案](https://github.com/CWT0611/KV260_AES_GCM)

---

**說明：** 本專案為 FPGA／嵌入式系統課程之教學與功能驗證作品，示範應用層 API 路由、AES-GCM 軟體加密與資料完整性驗證，並非經過完整安全稽核的正式產品。
