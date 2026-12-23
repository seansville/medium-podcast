# Medium → NotebookLM → YouTube 自動化

每次你在 Medium 發表新文章，這個工具會在你的 Mac 上自動：

1. **偵測新文章**：每小時讀一次你的 Medium RSS（`https://medium.com/feed/@你的帳號`）。
2. **產生影片**：用你的個人 Google 帳號登入 NotebookLM（現名 Gemini Notebook），建立筆記本、放入文章內容，產生「影片摘要」（Video Overview：投影片圖文 + AI 旁白）並下載 mp4。
   也可以改成「語音摘要」模式（雙人對談 Podcast 音檔 + 封面圖，用 ffmpeg 轉成影片）。
3. **上傳 YouTube**：用官方 YouTube Data API 上傳，標題、說明欄自動帶入文章標題與原文連結。
4. **通知你**：完成或失敗都會跳 macOS 通知。

每一步的進度都記在 `data/state.json`，中途失敗下次會從斷掉的地方接著做，同一篇最多重試 3 次。

> ⚠️ **NotebookLM 這段用的是非官方套件 [notebooklm-py](https://pypi.org/project/notebooklm-py/)**。
> Google 目前給個人帳號的官方 API 只能建筆記本、加來源，還不能產生影片或語音摘要。非官方套件可能因 Google 改版而失效，也有違反服務條款的風險。等官方 API 支援後，只要換掉 `src/medium_podcast/notebook.py`。

> ⚠️ **YouTube 上傳一開始會是「私人」影片**。Google Cloud 專案通過 YouTube API 審核前，透過 API 上傳的影片一律會被鎖成私人。你可以到 YouTube Studio 手動改成公開；想全自動公開，請申請審核（見下方第 6 步）。

---

## 安裝（只要做一次）

### 1. 安裝工具

```bash
# 沒有 Homebrew 的話先裝：https://brew.sh
brew install uv ffmpeg git
git clone https://github.com/seansville/medium-podcast.git ~/medium-podcast
cd ~/medium-podcast
uv sync
```

### 2. 填寫設定

```bash
cp config.example.toml config.toml
open -e config.toml
```

至少要改 `[medium] username`（你的 Medium 帳號，`@` 後面那段）。其他可調整的：

| 設定 | 說明 |
|---|---|
| `medium.include_tags` | 只處理有這些標籤的文章，例如 `["product", "tech"]`；空的代表全部 |
| `notebooklm.mode` | `video`（影片摘要，預設）或 `audio`（語音 Podcast + 封面） |
| `notebooklm.language` | `zh_Hant` 繁中、`en` 英文…… |
| `notebooklm.video_style` | `auto`、`whiteboard`、`watercolor`、`classic`… |
| `notebooklm.instructions` | 給 AI 的內容指示 |
| `youtube.privacy_status` | `private` / `unlisted` / `public`（未通過審核前都會變私人） |
| `youtube.title_template` / `description_template` | 影片標題與說明欄格式 |
| `youtube.playlist_id` | 自動加入播放清單 |

### 3. 登入 NotebookLM（你的個人 Google 帳號）

```bash
uv run notebooklm login
```

會開一個瀏覽器視窗，用你的 Google 帳號登入 NotebookLM 即可。登入狀態存在你自己的 Mac（`~/.notebooklm/`），不會上傳到任何地方。
排程每次執行前會自動刷新登入；如果之後收到「NotebookLM 登入」相關的失敗通知，重新執行這一步就好。

### 4. 建立 YouTube 上傳憑證（Google Cloud）

**這些金鑰只放在你的電腦裡，不要貼到任何聊天或 GitHub 上。**

1. 打開 [Google Cloud Console](https://console.cloud.google.com/)，用**擁有 YouTube 頻道的 Google 帳號**登入，建立新專案（名稱例如 `medium-podcast`）。
2. 到「API 和服務 → 程式庫」，搜尋 **YouTube Data API v3** 並按「啟用」。
3. 到「Google Auth Platform」（舊名「OAuth 同意畫面」）：
   - 使用者類型選 **外部（External）**，應用程式名稱、支援信箱填你自己的。
   - 在「目標對象」把自己的 Gmail 加為測試使用者。
   - **重要**：按「發布應用程式（Publish app）」改成「正式版（In production）」。停在「測試」狀態的話，授權每 7 天就會失效。發布後不需要送 Google 驗證，只是登入時會看到「Google 尚未驗證這個應用程式」，按「進階 → 前往（不安全）」即可，因為這是你自己的程式。
4. 到「用戶端（Clients）/ 憑證」→ 建立 **OAuth 用戶端 ID** → 應用程式類型選 **電腦版應用程式（Desktop app）**。
5. 下載 JSON，改名為 `client_secret.json`，放在 `~/medium-podcast/` 資料夾裡（已被 `.gitignore` 排除）。

### 5. 授權 YouTube 並檢查環境

```bash
uv run medium-podcast youtube-auth   # 開瀏覽器，選你的 YouTube 頻道並允許
uv run medium-podcast doctor         # 全部 ✅ 就可以了
```

### 6. 縮圖主持人照片

縮圖右側的虛構主持人是男、女各一組的照片，依旁白聲音自動挑選。產生方式見 [docs/host-prompts.md](docs/host-prompts.md)，只要做一次。
放好照片後執行 `uv sync --extra cutout`，讓程式能自動去背。

### 6b. 每集用 Gemini 生成主持人畫面（付費，約 US$0.07／張）

開啟後，每集縮圖都會由 Gemini 生成主持人配合內容的動作、表情、道具和場景，文字仍由程式排版。沒有金鑰或生成失敗時，自動改用免費版。

1. 到 [Google AI Studio 的 API 金鑰頁](https://aistudio.google.com/apikey)，按「Create API key」，選 `medium-podcast` 專案。
2. 生圖模型沒有免費額度，需要在該專案開通付款（AI Studio 會提示「Set up billing」）。建議在 Google Cloud「帳單 → 預算與快訊」設每月上限提醒，例如 US$5。
3. 在 `~/medium-podcast/` 建立 `.env`，只寫一行（不會上傳 GitHub，也不要貼到任何聊天）：
   ```
   touch .env && open -e .env
   # 內容：GEMINI_API_KEY=你的金鑰
   ```
4. （建議）把在 Gemini App 選定的主持人照片存成 `host/male/ref.jpg`、`host/female/ref.jpg`，Gemini 會照這張的長相生成，每集都是同一個人。.jpg、.jpeg、.png 都可以，直接用 Gemini 下載的檔案改名即可。
5. 確認 `config.toml` 的 `[thumbnail]` 裡是 `ai_scene = true`。

### 7.（選擇性）申請 YouTube API 審核，讓影片能直接公開

填寫 [YouTube API Services 稽核與配額表單](https://support.google.com/youtube/contact/yt_api_form)，用途照實寫「個人頻道，自動上傳自己 Medium 文章的影片摘要」。通過後把 `privacy_status` 改成 `public`。

---

## 測試一次

```bash
uv run medium-podcast list                       # 看 RSS 裡有哪些文章
uv run medium-podcast process <某篇文章網址>       # 手動跑一篇，大約 10–30 分鐘
```

## 開啟自動排程

```bash
./scripts/install_launchd.sh        # 每小時檢查一次（Mac 睡眠時錯過的會在喚醒後補跑）
tail -f data/pipeline.log           # 看紀錄
./scripts/uninstall_launchd.sh      # 關掉排程
```

第一次自動執行時，RSS 裡已經存在的舊文章只會被記為「已看過」，不會補做；之後發的新文章才會處理。想補做舊文章就用 `process <網址>`。

## 常見狀況

| 狀況 | 處理方式 |
|---|---|
| 通知「NotebookLM 登入」失敗 | `uv run notebooklm login` 重新登入 |
| `youtube-auth` 登入後出現 Google 400 錯誤 | 改用 `uv run medium-podcast youtube-auth --manual`，在手機或其他網路上打開網址授權，再把跳轉後的 localhost 網址貼回終端機 |
| 通知「YouTube 授權已失效」 | `uv run medium-podcast youtube-auth --manual` |
| 某篇失敗 3 次被標記 failed | 修好後 `uv run medium-podcast process <網址>` 重試 |
| 想處理已經不在 RSS 裡的舊文章 | `process <網址>` 會改讓 NotebookLM 直接讀網址；讀不到標題時加 `--title "標題"` |
| 想先看縮圖長怎樣 | `uv run medium-podcast thumbnail <網址>`（加 `--new` 換一組文字，`--gender male` 或 `female` 指定主持人） |
| 想更新已上傳影片的標題與說明 | `uv run medium-podcast update-youtube <網址>`（會重新請 NotebookLM 寫摘要） |
| 覺得語速太快或太慢 | 改 `config.toml` 的 `video.speed`（例如 0.9），再用 `process <網址> --reupload` 沿用原本的影片重新轉檔上傳 |
| 想換背景音樂 | 把 mp3/m4a 放進專案的 `music/` 資料夾（每集輪流）；建議用 YouTube Studio「音效庫」裡標示可免費使用的曲子。關掉：`[music] enabled = false` |
| 想整篇重做（重新產生、重新上傳） | `uv run medium-podcast process <網址> --force` |
| 影片都是私人 | 正常，見上方第 6 步 |

## 檔案說明

- `src/medium_podcast/feed.py`：讀 Medium RSS、把文章 HTML 轉成乾淨文字
- `src/medium_podcast/notebook.py`：NotebookLM 建筆記本、產生並下載影片/音檔
- `src/medium_podcast/video.py`：語音模式用，封面圖 + 音檔 → mp4
- `src/medium_podcast/youtube.py`：YouTube 授權與上傳
- `src/medium_podcast/pipeline.py`：整體流程、斷點續跑、重試
- `data/`：狀態、下載的影片、log、YouTube token（不進 git）
