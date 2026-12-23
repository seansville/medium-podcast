# 虛構主持人照片：產生方式

縮圖右側的主持人是一組可以重複使用的照片，男、女各一組，每組 6 張不同的表情或手勢。
照片只需要準備一次，之後每一集都在 Mac 上免費合成，不會再產生費用。

## 用 Gemini App 產生（用你現有的訂閱，不額外付費）

1. 打開 [Gemini](https://gemini.google.com)，新開一個對話，先貼上「基本設定」那段。
2. 第一張滿意之後，**在同一個對話裡**繼續貼下面的表情指令，一次一張，讓人物維持同一個長相。
3. 每張下載後依照表格的檔名存檔：男生放 `host/male/`，女生放 `host/female/`。
   例如 `host/male/surprised.png`。
4. 背景不用自己去背，程式會自動處理（第一次需要執行 `uv sync --extra cutout`）。

### 基本設定（男）

> Photorealistic studio portrait of a fictional Taiwanese man in his early 50s, a seasoned, scholarly tech podcast host with the air of a calm, experienced mentor who has seen it all. Short salt-and-pepper hair, slightly tousled, light grey stubble, warm and attentive eyes with faint smile lines, thin metal-framed glasses, no hat. Wearing a navy quarter-zip pullover over a light blue Oxford shirt, practical and understated. Chest-up framing, body turned slightly to the left of the frame. Plain light grey seamless studio background, soft even studio lighting, no glare on the glasses, sharp focus, 4:5 portrait. He is an original character and must not resemble any real actor, celebrity or public figure. Expression: steady, reassuring half-smile, looking at the camera.

### 基本設定（女）

> Photorealistic studio portrait of a fictional Taiwanese woman in her early 30s, a tech podcast host. Shoulder-length straight black hair, light natural makeup, no glasses, no hat. Wearing a charcoal blazer over a plain white t-shirt. Chest-up framing, body turned slightly to the left of the frame. Plain light grey seamless studio background, soft even studio lighting, sharp focus, 4:5 portrait. She is not any real or famous person. Expression: confident friendly smile, looking at the camera.

### 表情與手勢（同一個對話裡逐張貼上）

| 檔名 | 指令 |
|---|---|
| `smile.png` | （基本設定那張就是） |
| `surprised.png` | Same person, same outfit, same background and lighting. Now a genuinely surprised expression: eyebrows raised, mouth slightly open, looking at the camera. |
| `thinking.png` | Same person, same outfit, same background and lighting. Now thinking: one hand touching the chin, eyes looking up to the left. |
| `pointing.png` | Same person, same outfit, same background and lighting. Now pointing with the index finger toward the left edge of the frame, confident expression, looking at the camera. |
| `explain.png` | Same person, same outfit, same background and lighting. Now explaining: one open palm raised at chest height, facing toward the left of the frame, engaged expression. |
| `serious.png` | Same person, same outfit, same background and lighting. Now serious and a little concerned: slight frown, direct eye contact, no smile. |

檔名就是程式挑表情時用的名字。想加別的表情，取一個英文檔名放進去即可，例如 `laugh.png`。
