# Modex 图片与 Seedance 视频生成小网页

## MiniMax-H3 内网接入（2026-10-21）

页面新增独立「MiniMax-H3」标签，保留原「Seedance 视频」及「图片生成」。H3 通过 HTTPS 直连已授权的内网后端，不依赖 SSH 隧道或图床；不复用 Modex 密钥。现有 README 和 `.env.example` 中此前的 Seedance 模型/分组说明保持有效。

H3 支持文生视频、图生视频、参考视频生视频、参考图＋参考视频。选择模式后上传本地素材，填写描述，点击「开始生成 H3 视频」。参考图/视频可在提示词中用 `<Picture 1>`、`<Video 1>` 指代。图片 PNG/JPEG/WebP、最多20 MiB；视频 MP4/H.264或H.265、2–15秒、最多100 MiB。超过5秒的参考视频必须选取2–5秒片段。默认480p为864×480，新增768p高清为1344×768；均24fps。768p已开放5秒和10秒（实际5.167/10.125秒），四种方式均已实测；480p保留5秒。按用户要求不开放15秒。耗时、显存及验证边界见 [高清与长时长验收](docs/h3-hd-acceptance.md)。保留生成音轨，但声音可能很轻。

后端配置项为 `H3_BASE_URL`、`H3_API_KEY`、`H3_CA_BUNDLE`。已验收的高清时长由 `H3_PUBLIC_HD_DURATIONS=5,10` 控制；改配置后重启网页。密钥只写入已忽略的本机 `.env`，不要发送到浏览器或提交 Git。向后端管理员获取用于 TLS 校验的证书，保存到 `config/certs/h3-server.pem`，或通过 `H3_CA_BUNDLE` 指定文件。程序校验证书及后端地址。证书更新后替换本机文件并重启。

任务记录保存在 `output/h3/jobs/`，视频经过大小和SHA256校验后保存到 `output/h3/videos/`，由本地网页提供预览/下载。刷新后恢复最近记录，可展开「找回 H3 任务」选择历史记录，或输入 `job_...` 找回已有服务端任务；不会重新生成。取消请求不是取消成功，页面继续等待服务端终态。临时查询错误暂停自动查询，可手动恢复；自动查询最长3小时，停止观察不等于服务端停止。

创建前持久化请求和幂等键；上传失败不提交生成。提交超时保留「提交结果待确认」，新点击不会创建另一个任务。「确认提交结果」仅允许一次使用原键原请求的显式重放。结果未知时保留记录核对，不换键重投。只有当前本机未完成任务已结束，才接受下一次新生成；其他调用方仍可在服务器单卡队列排队。

本项目仍是绑定 `127.0.0.1:7860` 的单用户本地工具。Seedance/图片提供商的真实付费调用不属于H3验收；详情见 `docs/h3-integration-acceptance.md`。

使用 Python、Gradio、requests、Pillow 和 python-dotenv，在本地网页中通过 Modex 生成图片、提交视频生成任务，查看响应、任务状态和生成结果。

- **图片生成**：通过 `/v1/images/generations` 生成一张或多张图片，预览、下载，并可选作视频首帧。
- **文生视频**：输入提示词，使用 Seedance 2.0 格式时不发送 `content`。
- **图生视频（首帧）**：输入提示词和公网图片 URL，将图片作为 `first_frame`；也可配置图床自动上传本地图片。
- **参考视频生成**：输入提示词和公网视频直链（本页面支持 1–3 个），可再添加一张图片参考，用视频的动作、节奏或运镜指导生成。
- 默认使用当前文档的 Seedance 2.0 接口，也可切换到旧版 Modex 格式，生成或取回原有任务。
- 提交后自动提取任务 ID，轮询查询任务，取得视频 URL 后展示结果。

## 1. 安装

需要 **Python 3.10 或更高版本**。在项目目录中执行以下命令。

### Windows PowerShell

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
```

后续直接使用虚拟环境中的 Python，无需激活虚拟环境，也无需修改 PowerShell 执行策略。

### macOS / Linux

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
cp .env.example .env
```

如果已经有 `.env`，直接编辑现有文件即可。

## 2. 配置 `.env`

编辑项目目录下的 `.env`，将 Modex 地址和密钥占位值替换为实际配置，并确认视频模型是当前账号可用的名称：

```dotenv
MODEX_BASE_URL=https://your-modex-api.example.com
MODEX_API_KEY=replace-with-your-modex-api-key
DEFAULT_MODEL=dreamina-seedance-2-5-260628
DEFAULT_IMAGE_MODEL=gpt-image-2.5-sunburst
IMAGE_HOST_PROVIDER=none
IMGBB_API_KEY=
```

| 配置 | 含义 |
| --- | --- |
| `MODEX_BASE_URL` | Modex 服务根地址，例如 `https://your-modex-api.example.com`。不要包含 `/v1` 或图片、视频接口路径，程序会追加所需路径。图片与视频共用此地址，无需为图片另换接口地址。 |
| `MODEX_API_KEY` | 你的 Modex API Key。图片和视频请求共用，通过 `Authorization: Bearer ...` 请求头发送。 |
| `DEFAULT_MODEL` | 账号实际可用的 Seedance 模型标识，用作页面 `model` 的默认值，也可以在页面修改。示例为 `dreamina-seedance-2-5-260628`；参考视频功能还需确认该模型及令牌分组支持多模态输入，实际以账号开放的能力为准。 |
| `DEFAULT_IMAGE_MODEL` | 图片模型默认值为 `gpt-image-2.5-sunburst`，可在图片生成页修改。该名称来自账号模型截图；API 文档的请求示例使用 `gpt-image-2`，实际可用模型以账号为准。 |
| `IMAGE_HOST_PROVIDER` | `none`（默认）或 `imgbb`。选择 `imgbb` 后，在提交需要图片的视频任务时自动上传本地图片并传入返回的 URL。 |
| `IMGBB_API_KEY` | ImgBB 单独提供的 API Key，仅启用 `imgbb` 时需要。不要填写 Modex 密钥，也不要复制其他项目的密钥。 |

地址和 Modex 密钥为占位值，视频模型为示例，请以 Modex 提供的实际信息为准。应用读取 `app.py` 同目录的 `.env`，已有的系统环境变量优先。修改 `.env` 后重新启动应用。已有配置文件无需重建；新增的图片模型和图床配置可按需补充。

切换视频模型只需更新 `DEFAULT_MODEL`，重启后刷新页面，在“模型与接口设置”中确认新模型；继续使用 Seedance 2.0 协议时，接口格式保持“Seedance 2.0（当前文档）”。程序原样发送模型名，无需修改 Python 代码，也不会自动替换成其他模型。

项目没有独立的分组配置，也不在视频请求中发送 `group`。如果在 Modex 后台切换同一个 API 令牌的分组（例如从 `default` 切回视频分组），且密钥和服务地址不变，本地无需再改分组；如果为新分组创建了新令牌，则需自行更新 `.env` 中的 `MODEX_API_KEY`。图片和视频共用该密钥，更换令牌时也需确认其图片模型权限。

## 3. 启动

Windows PowerShell：

```powershell
.\.venv\Scripts\python.exe app.py
```

macOS / Linux：

```bash
.venv/bin/python app.py
```

如果已经激活虚拟环境，也可以直接运行：

```bash
python app.py
```

浏览器打开 [本地网页](http://127.0.0.1:7860)。应用默认绑定 `127.0.0.1:7860`，关闭 Gradio 公网分享（`share=False`）。在启动终端按 `Ctrl+C` 停止服务。

页面采用深色创作台布局：左侧填写画面描述与生成参数，右侧优先展示视频或图片预览。视频模型与接口格式收在“模型与接口设置”中，图片模型收在“模型设置”中；图床说明、已有任务查询、原始链接与接口响应也可按需展开。

### 取回已有任务的视频

如果之前已经生成成功，但没有显示视频，或刷新页面后丢失结果：展开“模型与接口设置”，将“接口格式（生成与查询共用）”设为创建该任务时使用的格式；再展开“找回已有任务”，在“任务 ID”中粘贴原来的 `task_id`，点击“查询已有任务”。程序只查询原任务，识别视频地址后直接显示播放器及可复制的 URL，不会新建生成任务。如果任务仍在处理中或已完成但地址尚未就绪，页面每 30 秒自动检查一次，最多继续 2 小时。

新提交的任务会自动填入“找回已有任务”中的“任务 ID”。快速轮询超时或网络查询暂时失败后，不必复制 ID 或重新生成：保持页面打开即可继续自动取回结果，也可点击“立即查询当前任务”马上检查。“暂停自动查询”只停止本页查询，不取消服务端生成；点击“立即查询当前任务”可恢复。当前任务的恢复查询沿用创建/首次查询时的接口格式，不受之后修改表单下拉框影响。任务信息仅保留在当前页面会话中，刷新或关闭页面前请保留 ID，重新打开后可通过“找回已有任务”恢复。

## 4. 生成图片

1. 打开“图片生成”标签页，在“模型设置”中确认图片模型是当前账号可用的名称，默认 `gpt-image-2.5-sunburst`。
2. 在“画面描述”中输入 `prompt`（1–4000 字符），选择生成数量（1–10）、图片尺寸、图片质量和文件格式。
3. 点击“开始生成图片”，等待接口返回后查看右侧画廊、下载文件；原始链接与响应摘要可在“图片链接与响应详情”中展开。
4. 如需继续生成视频，选择生成的图片并点击“用于视频首帧 →”，检查视频页的画面描述和参数后再点击“开始生成视频”。此操作只填写表单，不自动生成视频。

质量可选 `low`、`medium`、`high`、`auto`，输出格式可选 `png`、`jpeg`、`webp`。尺寸选项参考服务方文档；实际支持的尺寸、数量及质量组合取决于账号和所选模型，接口拒绝参数时请根据响应调整。

应用兼容图片结果中的 URL 和 `b64_json`，将可下载或解码的图片保存到 `output/images/`，供预览和下载。源 URL 下载失败时仍保留该 URL，便于直接打开或另行下载；程序不会因此重新生成图片。图片文件保留在本机，可在关闭应用后删除 `output/images/` 释放空间。

选作视频首帧时，可用的源 URL 直接填入视频表单；本地图片需通过下述图床功能转换为 URL，或自行填写可访问的图片直链。图片生成本身不需要配置图床。

图片生成连接超时为 **10 秒**、读取超时为 **600 秒**，程序不会自动重试生成 POST 请求。超时或连接中断时，服务端仍可能已处理请求；再次提交前请先检查 Modex 平台记录，避免重复生成。

## 5. 测试文生视频

1. 展开“模型与接口设置”，确认“视频模型”中的 `model` 是当前账号可用的模型，接口格式选择默认的“Seedance 2.0（当前文档）”。
2. 在“创作方式”中选择“文字生成”（`text2video`）。
3. 在“画面描述”中输入 `prompt`，例如：`清晨的海边，一只海鸥掠过浪尖，镜头缓慢向前推进。`
4. 选择清晰度、画面比例，设置视频时长 `duration`、随机种子 `seed`、生成音频和添加水印选项，点击“开始生成视频”。
5. 在右侧预览区查看状态与视频；原始链接及接口响应可展开“视频链接与任务详情”查看。

Seedance 2.0 初始参数为清晰度 `720p`、画面比例 `16:9`、时长 `5` 秒、随机种子 `0`，开启生成音频、关闭水印。清晰度下拉框包含 `480p`、`720p`、`1080p`；比例下拉框包含 `16:9`、`9:16`、`1:1`、`4:3`、`3:4`、`21:9`、`adaptive`。具体模型支持的清晰度、比例、时长和 seed 范围以模型文档为准。

文生视频模式下，保留的图片或参考视频输入不会进入请求。选择旧版 Modex 格式后，页面改为宽高输入，初始宽 `1280`、高 `720`，请求中 `n` 固定为 `1`。

## 6. 测试图生视频

### 使用图片 URL

1. 在“创作方式”中选择“图片驱动”（`image2video`）。
2. 在“画面描述”中填写描述图片如何运动的 `prompt`。
3. 在“首帧图片链接（优先使用）”中填写 Modex 服务可以直接访问的 HTTP(S) 图片 URL，或使用“上传本地图片”。
4. 设置模型和生成参数，点击“开始生成视频”。
5. 等待轮询结果，查看返回内容和视频。

图片地址应直接返回图片内容。`localhost`、本地文件路径，以及需要浏览器登录才能访问的页面通常无法供 Modex 服务读取。同时提供 `image_url` 和 `image_upload` 时，仅使用 `image_url`。Seedance 2.0 请求将图片放入 `content`，使用 `type: "image_url"`、`role: "first_frame"` 和嵌套的 `image_url.url`；旧版 Modex 格式仍发送原有 `image` 字段。

### 自动上传本地图片到图床

Seedance 通过图片 URL 接收素材。本项目参考 ArcReel 的 ImgBB 上传流程，在本地图片与视频接口之间完成转换。在 `.env` 中设置并重启应用：

```dotenv
IMAGE_HOST_PROVIDER=imgbb
IMGBB_API_KEY=replace-with-your-imgbb-api-key
```

将“首帧图片链接（优先使用）”或“参考图片链接（可选，优先使用）”对应的 `image_url` 留空，在“上传本地图片”（`image_upload`）中选择本地图片。点击“开始生成视频”提交图片驱动或视频参考任务时，应用将图片通过 multipart 表单发送到 `https://api.imgbb.com/1/upload`，字段为 ImgBB 的 `key` 和图片 `image`，读取响应中的 `data.url` 后再提交给视频模型。Modex 密钥不会用于图床认证。

本地上传支持 PNG、JPEG、WebP、GIF，文件不得超过 **32 MiB**，图片不得超过 **4000 万像素**；应用在上传前校验格式、大小和像素数量。

启用图床意味着所选素材会传至配置的第三方服务，并产生可访问的图片 URL。只有提交需要图片的视频任务时才会上传；选择和预览图片不会触发上传。`image_url` 非空时优先使用该 URL，不额外上传；文生视频模式也不会上传保留的图片。

默认 `IMAGE_HOST_PROVIDER=none`，本地图片仍可选择和预览，但仅有本地图片时会提示配置图床或填写 `image_url`，不会创建视频任务。图床密钥缺失、上传失败或返回无效 URL 时，同样停止视频提交；可改用手动图片 URL。图生视频模式下，未填写 URL 且未上传图片时也不会提交任务。

## 7. 使用参考视频生成

1. 展开“模型与接口设置”，选择“Seedance 2.0（当前文档）”，在“视频模型”中填写账号可用且支持多模态输入的 Seedance 2.0 `model`。
2. 在“创作方式”中选择“视频参考”（`reference2video`）。
3. 在“参考视频链接”中填写公网视频直链，**每行一个，本页面要求 1–3 个**。
4. 在“画面描述”中填写 `prompt`，说明希望参考哪些动作、节奏、镜头或风格。例如：`参考视频1的运镜和动作节奏，生成一个人在海边奔跑的镜头。`
5. 如需保留主体外观或图片风格，在“参考图片链接（可选，优先使用）”（`image_url`）中添加一张公网图片，或在启用图床后使用“上传本地图片”；提示词可补充：`保持图片1中的主体外观。` 仅使用文字和视频时留空即可。
6. 设置清晰度、比例、时长、seed、音频及水印，点击“开始生成视频”，等待任务结果和下载缓存。

此模式中的图片使用 `reference_image`，作为主体或风格参考，不保证与首帧完全一致。每个视频使用 `reference_video`；请求不会混入图生视频模式的 `first_frame`。

参考视频地址必须直接返回视频文件，分享页面、需登录的网页、本地文件路径均不适用。当前没有本地视频上传功能；本地图片可按上一节配置自动上传。请确保上游服务可以访问 URL；素材时长、文件大小等限制以所选模型文档为准。

## 8. 接口与响应兼容

### 图片生成

```text
POST {MODEX_BASE_URL}/v1/images/generations
Authorization: Bearer {MODEX_API_KEY}
Content-Type: application/json
```

请求示例（模型以账号实际权限为准）：

```json
{
  "model": "gpt-image-2.5-sunburst",
  "prompt": "清晨海边的灯塔，柔和的自然光，细腻插画。",
  "n": 1,
  "size": "1024x1024",
  "quality": "auto",
  "output_format": "png"
}
```

生成响应支持 `data` 数组中每张图片的 `url` 或 `b64_json`。本轮实现的是图片生成，未接入图片编辑接口和聊天补全接口。图片下载请求不携带 Modex API Key。

展开“图片链接与响应详情”可查看返回、保存和失败数量，以及接口提供的 `created`、`usage` 等摘要；源 URL 在“图片原始链接”中单独显示。Base64 图片正文不会写入日志或显示在响应区域。

### Seedance 2.0（默认）

提交任务：

```text
POST {MODEX_BASE_URL}/v1/videos
Authorization: Bearer {MODEX_API_KEY}
Content-Type: application/json
```

顶层参数为 `model`、`prompt`、`resolution`、`ratio`、`duration`、`seed`、`generate_audio`、`watermark`；图片或参考视频通过 `content` 传入。文生视频不发送 `content`。此格式不发送旧版的 `width`、`height`、`n`、`image`，也不在 `metadata` 中重复传参。

以下为“图片 + 参考视频”请求示例，示例素材 URL 需替换为真实直链：

```json
{
  "model": "doubao-seedance-2-0-260128",
  "prompt": "参考视频1的运镜，保持图片1中的主体外观，生成海边奔跑的镜头。",
  "content": [
    {
      "type": "image_url",
      "role": "reference_image",
      "image_url": {"url": "https://example.com/subject.jpg"}
    },
    {
      "type": "video_url",
      "role": "reference_video",
      "video_url": {"url": "https://example.com/motion.mp4"}
    }
  ],
  "resolution": "720p",
  "ratio": "16:9",
  "duration": 5,
  "seed": 0,
  "generate_audio": true,
  "watermark": false
}
```

只参考视频时，移除图片这一项即可。查询接口：

```text
GET {MODEX_BASE_URL}/v1/videos/{task_id}
```

### 旧版 Modex（兼容原有任务）

页面选择“旧版 Modex（兼容原有任务）”后，生成和查询均使用原路径：

```text
POST {MODEX_BASE_URL}/v1/video/generations
GET {MODEX_BASE_URL}/v1/video/generations/{task_id}
```

请求体保留 `model`、`prompt`、`width`、`height`、`duration`、`n: 1`、`seed`，图生视频额外包含 `image`。旧版格式不提供参考视频、音频或水印参数。生成与查询共用同一个接口格式选择；取回旧任务时应选回旧版，避免查错接口。

### 视频响应解析

| 数据 | 兼容的返回字段 |
| --- | --- |
| 任务 ID | `id`、`task_id`、`data.id`、`data.task_id` |
| 状态 | `status`、`data.status` |
| 视频地址 | `video_url`、`data.video_url`、`data.result_url`、`data.data.content.video_url`、`metadata.url`、`data.metadata.url`、`url`、`data.url` |

对于 Modex 包装后的响应，也支持从 `data.data` 读取状态与结果字段。任务失败时，状态区域会直接显示 `fail_reason` 或 `error.message` 中的具体原因，同时保留完整接口响应；外层 `code: "success"` 仅表示本次查询成功，不代表视频生成成功。

解析时优先使用明确的 `video_url`（含 `content.video_url`），再依次读取 `result_url`、`metadata.url` 和通用 `url`。`result_url` 中的错误文字会被跳过；查询用的任务 ID 优先读取 `task_id`，避免误用 Modex 任务记录的数字 `id`。

接口响应会打印到启动终端，并显示在网页中；响应中出现当前 API Key 时会脱敏。获得任务 ID 后默认每 **5 秒**查询一次，快速轮询时限为 **15 分钟**，到达边界仍会做最后一次查询。网页随后自动转为每 **30 秒**检查一次，最多再检查 **2 小时**；不占用持续生成队列。网络错误、请求超时、HTTP 429/5xx 也会进入后续查询；401/403/404 等错误则暂停，修正配置后可手动恢复。后续查询保留提交记录与最近记录，最多 240 条。任务失败时停止；成功但暂未返回 URL 时继续检查。请求连接超时为 **10 秒**，读取超时为 **60 秒**；正在进行的请求仍受单次请求超时控制。可在 `app.py` 调整轮询常量。程序不会自动重试创建任务的 POST 请求，避免重复创建视频任务。

视频结果使用浏览器播放器，可按需直接播放返回的 HTTP(S) 视频地址。播放器不预加载视频，以免与后台下载争抢带宽。即使视频地址失效或浏览器不支持其编码，任务状态、接口响应和可复制的视频 URL 仍然显示。

### 视频下载与缓存

取得视频 URL 后，页面会自动在后台准备下载，显示已下载大小和速度。准备完成后点击 **“下载视频”**，浏览器从本机缓存保存文件，无需再次从视频源站下载。已有任务也可以通过“找回已有任务”使用这一流程；失败时点击“重试下载”，或展开“视频链接与任务详情”复制原始视频 URL 下载。

- 视频达到 4 MiB、源站支持 HTTP Range 且提供内容校验标识时，使用最多 **4 路并行下载**。如果源站不支持或拒绝分段请求，自动改用单连接流式下载。
- 完整文件保存到项目的 `output/videos/`，相同完整 URL 的重复请求复用缓存；并发请求同一视频也只下载一次。签名或查询参数变化会被视为新 URL。
- 缓存准备独立于视频生成和查询，不会因源站下载缓慢而延迟展示任务结果。源站拒绝访问或下载中断时，不会把半个文件作为完整视频提供。
- 最多同时准备 2 个视频，每个视频上限 2 GiB、准备时限约 30 分钟。下载请求不会携带 Modex API Key。缓存保留在本机，可在关闭应用后手动删除 `output/videos/` 释放磁盘空间；Gradio 还会在其临时目录中保存下载文件副本。

并行连接可能改善源站单连接限速；首次下载仍受源站和本机网络影响，无法保证固定提速倍数。缓存完成后的重复下载不再依赖源站速度。播放仍使用原始链接；希望避免播放占用下载带宽时，可等本地下载准备完成后再播放。

如果没有提取到任务 ID 或视频 URL，原始响应仍可查看，便于根据服务实际协议调整解析逻辑。

### 已核对的 API 文档

**2026-09-22** 核对了[图片生成](https://docs-api.apifox.cn/448781618e0)、[图片编辑](https://docs-api.apifox.cn/455985328e0)、[首尾帧生成视频](https://docs-api.apifox.cn/456703628e0)和[多模态视频生成](https://docs-api.apifox.cn/456703644e0)。图片编辑文档仅用于参考 `b64_json` 响应结构；当前页面没有实现图片编辑。图片生成文档示例模型为 `gpt-image-2`，本项目依据账号截图默认填入 `gpt-image-2.5-sunburst`，并允许在页面修改。

参考视频功能依据 [SeeDance2 系列视频生成说明](https://docs-api.apifox.cn/8754523m0)、[多模态视频生成](https://docs-api.apifox.cn/456703644e0)、[首尾帧生成视频](https://docs-api.apifox.cn/456703628e0) 和 [查询视频生成结果](https://docs-api.apifox.cn/456703505e0) 整理。模型可用性及素材限制仍以服务方当前文档和账号权限为准。

同时核对了相邻的[文生视频](https://docs-api.apifox.cn/456703490e0)、[多图参考生成](https://docs-api.apifox.cn/456703635e0)和[官方格式参数生成](https://docs-api.apifox.cn/456704217e0)。后者支持将参数放入 `metadata`，与顶层同名时优先使用 `metadata`；本项目统一采用顶层写法。旁边的[官方透传创建任务](https://docs-api.apifox.cn/514794354e0)使用独立的 `/api/v3/contents/generations/tasks` 协议，本页面没有混用该路径与响应格式。

**2026-10-08 复核**：上述兼容视频接口仍采用 JSON、顶层参数和 `content[].image_url.url`；首帧图片用 `first_frame`，多模态参考图片用 `reference_image`。另行读取的 [CreateAsset 上传素材](https://docs-api.apifox.cn/514860508e0)要求公网 URL，明确不接受 Base64 或代传文件，其示例为 `AssetType`、`URL`、`GroupId`、`Name`，未列出 `Moderation`。这是独立的 `/volc/?Action=CreateAsset&Version=2024-01-01` 素材库协议，本项目不直接调用它；不能将该路径或官方透传路径直接替换进 `/v1/videos` 的请求。

分组能力须单独核对：[系列说明](https://docs-api.apifox.cn/8754523m0)将 `default` 的虚拟人像/真人接口限制明确标在 `doubao-seedance-2.0` 系列，并列出 `sd-svip` 的虚拟人像支持；文档未明确这条限制与 `dreamina-seedance-2-0-260128` 的映射关系。使用人像素材前需向服务方确认该模型和令牌分组的能力，程序不据此自动换组或替换模型。此次核对是文档与本地请求结构对照，不代表真实账号或上游通道已验证可用。

## 9. 本地验证

安装依赖后，运行基于模拟响应的单元测试：

```bash
python -m unittest discover -s tests -v
```

Windows 未激活虚拟环境时使用：

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

macOS / Linux 未激活虚拟环境时使用：

```bash
.venv/bin/python -m unittest discover -s tests -v
```

这些测试不调用真实的 Modex 生成接口或 ImgBB 上传接口。图片生成与图床行为使用模拟响应验证；视频下载测试通过本机 HTTP 服务验证分段拼接、缓存复用、普通下载回退和失败清理。实际模型名、支持的参数、查询路径和上传权限仍应以你的服务配置为准。

## 10. 常见问题

| 现象 | 排查方式 |
| --- | --- |
| 提示缺少配置 | 检查项目目录是否有 `.env`，确认 Modex 地址和密钥已填写，并为所用功能配置可用模型后重启应用。使用本地图片生成视频时，还需启用图床并填写独立的图床密钥，或改填图片 URL。 |
| `401` / `403` | 检查 API Key、账号权限以及模型访问权限。 |
| `404` | 检查服务根地址是否重复包含 `/v1`，确认所选接口格式受服务支持；查询已有任务时需选中创建时的格式。 |
| `400` / `422` | 根据显示的响应检查模型名、清晰度或尺寸、比例、时长、seed，以及图片/视频直链和模型支持的输入格式。 |
| `429` | 服务请求频率或额度受限，根据接口返回说明处理后再提交。 |
| `preupload image_url ... API not found ... /api/v1/asset-groups` | 错误发生在服务端预上传图片、创建素材组时。本项目只发送视频请求及图片 URL，不调用该素材组路径；请服务方核对通道的素材库地址及接口版本，不能仅凭此错误认定图片 URL 格式有误。 |
| `cloudwise CreateAsset failed: InvalidParameter.Moderation ... not supported for CN region` | 上游拒绝了 CN 区域不支持的参数。本项目未发送 `Moderation`；请服务方检查素材预上传适配层的参数及区域配置。这不是图片内容审核未通过的结论。上述预上传失败均不自动重试，是否创建任务或产生费用需核对服务端记录。 |
| 上传图片后没有创建任务 | 本地图片仅在提交时上传。检查 `IMAGE_HOST_PROVIDER=imgbb` 和 `IMGBB_API_KEY`，保存后重启；图床未启用、上传失败或 URL 无效时不会提交视频，也可改用 `image_url`。 |
| 图片模型不可用或参数被拒绝 | 默认 `gpt-image-2.5-sunburst` 来自账号截图，文档示例为 `gpt-image-2`；在图片生成页填写当前账号实际开放的模型，并按响应调整尺寸、数量或质量。 |
| 图片已生成，但本地下载失败 | 页面保留源 URL，可尝试直接打开；不要为下载问题再次点击生成。URL 的有效期和访问限制由上游决定。 |
| 生成图片后用于视频失败 | 若结果只有本地文件或 Base64，需要配置 ImgBB 才能供 Seedance 读取；也可自行上传后填写可访问的图片直链。选择首帧只填写视频表单，仍需手动提交视频。 |
| 参考视频未提交 | 选择 Seedance 2.0 格式，填写 1–3 个完整 HTTP(S) 视频直链，每行一个；检查所选模型是否支持多模态输入。 |
| 接口返回非 JSON | 网页会显示可读错误及响应内容；检查地址、代理和服务状态。 |
| 提交连接失败或超时 | 检查网络和服务状态；读取超时不一定代表服务未创建任务，重新提交前先检查服务端任务记录。 |
| 轮询超时 | 服务端任务未取消。保持页面打开，网页会每 30 秒继续检查；也可点击“立即查询当前任务”，成功后自动回填视频、URL 和下载入口。后续检查达到 2 小时会暂停，可手动继续。刷新页面后用原 task_id 查询恢复。 |
| 有视频 URL，但无法播放 | 打开返回的视频地址检查可访问性、有效期及浏览器对视频编码的支持。 |
| 视频下载很慢 | 查看“下载进度”，等待后台准备完成后使用“下载视频”；播放器或原始 URL 的下载仍直接访问源站。若进度持续不动，可重试下载，或检查本机网络、代理及源站状态。 |
| 下载准备返回 `403` 或链接过期 | 使用原 `task_id` 重新查询并尝试下载；若上游仍返回同一失效链接，需要联系服务方刷新结果地址。 |
| `output audio may be related to copyright restrictions` | 服务端提示生成的音频可能涉及版权限制，任务已失败。若只需要无声视频，可在 Seedance 2.0 格式中取消“生成音频”，后续新任务会发送 `generate_audio: false`；这不会改变已有失败任务。也可提供任务 ID 和错误原文给 Modex 排查。 |
| `preupload video_url ... input video may be related to copyright restrictions` | 上游素材库在参考视频预上传/处理阶段将输入视频判定为可能涉及版权限制，并返回提交失败；这条提示不等于对素材版权的法律认定。可换用自己的原创视频验证，或将原始错误中的 Request ID、素材 ID 和错误原文提供给服务方排查误判。“生成音频”控制输出音频，不会关闭输入视频审核。页面会显示对应中文提示并保留原始错误，不自动重试；是否产生任务或费用需查询服务端记录。 |
| 端口 `7860` 被占用 | 停止占用端口的旧实例，或修改 `app.py` 中启动时的端口。 |

## 文件结构

```text
app.py              配置、请求构造、响应解析、轮询与 Gradio 页面
ui_theme.py         深色创作台主题与页面样式
image_generation.py 图片生成请求、结果解析与本地图片保存
image_hosting.py    本地图片校验、ImgBB 上传与公网 URL 转换
video_download.py   后台下载、并行分段校验与本地视频缓存
requirements.txt    Python 依赖
.env.example        环境变量模板
README.md           安装与使用说明
tests/              模拟接口测试
output/images/      生成图片的本地文件（运行时创建）
output/videos/      生成视频的本地缓存（运行时创建）
```
