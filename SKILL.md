---
name: media-content-understanding
description: Read and distill public Douyin or Bilibili links, including Douyin long text and image posts, into concise evidence-linked analysis packages. Also collect and batch-analyze recent works from an authorized user's Douyin likes or favorites through an isolated browser profile. Use captions or ASR for video, and provenance-separated author text, image OCR, and visual inference for non-video posts. Do not use for Obsidian ingestion, download-only requests, private/paid media, or ordinary video editing.
license: Apache-2.0
metadata:
  version: "v0.4.1"
  supported-platforms: "douyin,bilibili"
---

# 抖音与哔哩哔哩公开内容理解

把用户提供的公开抖音或哔哩哔哩链接转换为可阅读、可审计的媒体理解包。支持视频，也支持抖音长文本、图集和图文混合内容。只负责获取、转写、视觉理解、内容提炼和保留必要证据；不负责 Obsidian 入库、知识分类或把单个来源封装成新 Skill。

## 首选入口

先确定 Skill 根目录为 `<skill_dir>`，然后运行：

```bash
python3 <skill_dir>/scripts/run_mcu.py doctor
python3 <skill_dir>/scripts/run_mcu.py analyze "<视频链接>" --focus "<用户关注点>"
```

如果项目通过 `uv` 安装，也可运行：

```bash
uv run mcu doctor
uv run mcu analyze "<视频链接>"
```

统一 CLI 负责来源规范化、平台回退、字幕/ASR、故事板、外部视觉路由、理解包初始化和验证。不要在每次任务中重新拼装下载命令。

## 输入

- 单条模式：一个抖音或哔哩哔哩公开链接，可以是视频或抖音 `/note/` 非视频内容。
- 列表模式：用户明确要求的抖音 `likes` 或 `favorites`、数量（1–100）和可选关注点；必须使用用户已授权的 Skill 专用浏览器档案。
- 可选：用户关注点、输出目录、分析深度。
- B站链接可能是短链、普通视频或指定分P；如果用户给出合集但未指定范围，先说明将处理的分P范围。

只接受 `http`/`https`，并限制到抖音和哔哩哔哩域名。不得处理内网 URL、链接中的账号密码、DRM、付费、私密或绕过访问控制的内容。

## 内容标题与文件夹命名

- 每个新交付的理解包用与实际内容相关的精炼标题命名，不用平台名、作品数字 ID 或整段分享文案作为目录名。通常使用“主题/工具 + 核心机制或用途”，建议 8–24 个汉字左右；英文工具名可保留，不为凑长度损失辨识度。
- 获取阶段默认以清理后的来源标题建目录（最多 40 字符）；已知合适标题时可用 `analyze --title "<短标题>"`。这只是初始命名，截断原标题不等于内容提炼。
- 完成文字和视觉复核后，根据真实内容确定标题，再执行 `finalize <package_dir> --title "<精炼标题>"`，例如“Codex 长任务记忆机制”“anything2explainer 科普视频制作”。无法取得内容时不猜标题，保持待复核状态并说明缺口。
- 同名自动加“（2）”“（3）”，不覆盖已有包；来源 ID 和原标题保留在 manifest 中。以命令返回的 `package_dir` 为准交付 Markdown 和 HTML，不继续引用旧路径。
- 点赞/收藏批次结束后逐条命名；命令会同步 `batch-manifest.json` 和 Markdown/HTML 索引，索引显示内容标题。运行中的批次禁止改名。批次总目录仍使用列表类型和时间戳区分任务。
- 不自动批量改动历史目录。旧包不带 `--title` 执行 `finalize` 时保持原路径；也不要直接用 shell 改名导致批次链接失效。

## 个人列表模式

用户要求“最近 N 条点赞/收藏”时，不要使用宿主屏幕逐条点击；调用随 Skill 分发的确定性 CLI：

```bash
python3 <skill_dir>/scripts/run_mcu.py analyze-list --platform douyin --list-type likes --limit 20 --background-only
```

- 如果用户只允许测试采集而不允许分析，必须加 `--dry-run`；它不创建批次、不下载媒体、不调用模型。
- 首次登录需去掉 `--background-only`，由用户在专用窗口中主动完成；不得自动绕过验证。
- 中断后使用 `analyze-list --resume <batch_dir> --background-only`，不重复处理已完成项。
- 首版串行处理，单条 `vision.max_visual_calls` 和整批 `batch.max_total_visual_calls` 同时生效。

命令、输出契约、跨 Agent 调用和实现技术见 [references/douyin-list-collection.md](references/douyin-list-collection.md)。

## 标准流程

### 1. 环境检查

运行 `mcu doctor`。根据结果处理：

- 缺少 FFmpeg：视频抽帧和音频提取不可用，先安装或使用宿主等价工具。
- 缺少 `faster-whisper`：有平台字幕时可继续；无字幕时安装 ASR 可选依赖或使用原生视频视觉模型。
- 缺少 Playwright：先尝试 `yt-dlp`；只有平台风控导致失败时再建议安装浏览器回退。
- 没有外部视觉 provider：宿主 Agent 支持视觉时继续；否则只能生成文字降级结果。

安装与跨平台说明见 [references/installation.md](references/installation.md)，配置规则见 [references/configuration.md](references/configuration.md)。

### 2. 获取来源

获取链由 CLI 维护：

1. 解析分享短链并验证最终域名。
   公开 `iesdouyin.com/share/note/<id>/` 只做到标准 `/note/<id>` 的窄规范化；`v.douyin.com` 必须解析到具体 `/note/` 或 `/video/` 作品页，不得把用户主页的预览媒体当成目标作品。
2. 使用内置 `yt-dlp` 适配器获取元数据、字幕和媒体。
3. 失败后按配置使用 Playwright 真实浏览器回退；不得自动导入个人 Chrome 或 Ego 的 Cookie。
4. 如果平台要求登录，可由用户明确配置 `browser_profile_dir` 并在该 Skill 的专用窗口中主动登录；未配置时不跨任务保存登录态。`cookie_browser` 只用于用户另行授权 `yt-dlp` 读取指定浏览器 Cookie。
5. Playwright 捕获媒体时只能为每个候选 URL 读取浏览器判定适用的 Cookie；跨域重定向必须移除 Cookie 和认证头，初始及每次重定向目标都必须是公开网络地址。
6. 所有适配器失败后，保留脱敏错误并建议用户上传本地媒体；不得输出 Cookie 或带签名的媒体 URL。

平台差异与失败处理见 [references/platform-adapters.md](references/platform-adapters.md)。

### 3. 获取文字

先读取获取器返回的 `content_kind`。`long_text`、`gallery` 或抖音图文 `mixed` 进入非视频流程：

- `source-content.md` 只写作者直接正文和来源元数据。
- 原序图片使用 `image_index` 登记；`image-analysis.md` 分开 OCR、直接可见事实与带置信度的视觉推断。
- 外部图片分析必须通过现有视觉路由，复用 `max_visual_calls`、`max_upload_mb`、provider 单图限制和脱敏错误契约。无外部 provider 时由宿主 Agent 对照包内图片校订。
- 无音视频时不创建或声明 transcript、转写方式、时间点、时间范围或短片目录。

只有 `video` 进入以下字幕/ASR 优先级：

按以下优先级：

1. 平台人工字幕。
2. 平台自动字幕。
3. 本地 `faster-whisper` 带时间戳 ASR。
4. 支持原生视频的视觉模型分段转写。
5. 都不可用时生成 `partial` 包，并明确没有可靠语音转写。

不得用画面字幕片段冒充完整逐字稿。字幕、ASR 和画面 OCR 需要在输出中标明来源。

视频只有背景音乐、无有效旁白或画面文字承担主要信息时，读取 [references/screen-text.md](references/screen-text.md)。无转写会自动启动本地画面 OCR；已知字幕主导时用 `analyze --screen-text` 强制启动。文字和帧图保存在包内 `screen-text/`，不要把它写成 ASR 成功。逐时段复核后才能把 `content.screen_text_review` 设为 `completed` 并运行 `finalize`。无法覆盖全片时保持 `partial`。

### 4. 视觉触发

以下情况必须检查画面：

- “这个效果”“像这样”“这里可以看到”等指代表达。
- 操作路径、界面、布局、动画、图表、参数、代码或前后变化。
- ASR 中的产品名、字段名或参数可能识别错误。
- 用户明确要求保存效果图或操作片段。

CLI 会先生成稀疏故事板。Agent 必须复核故事板，只保留真正承载信息的画面：

- 静态界面、代码、参数、流程图：保存清晰截图。
- 动画、转场、交互或状态变化：保存覆盖动作前后的短片，通常 10–20 秒。
- 相同画面只保留最完整、最清晰的一份。
- 每项证据记录时间点、保留原因和画面含义。

视觉模型路由和错误分类见 [references/visual-routing.md](references/visual-routing.md) 与 [references/error-catalog.md](references/error-catalog.md)。

### 5. 视觉模型回退

1. 从配置中筛选已启用且能力匹配的外部模型，按 `priority` 升序调用。
2. 单个模型失败时读取报告中的错误类型和建议，告诉用户后继续下一个模型。
3. 原生视频转写、重试、故障切换、摘要和复核共享 `max_visual_calls`；不要绕过预算另行调用相同 provider。
4. 主模型明确返回结构化低置信度标记时，按配置使用下一模型复核；标记会保留在报告而从用户正文中移除。
5. 外部模型全部失败后，宿主支持视觉则由宿主完成故事板检查。
6. 宿主也不支持视觉，而内容又必须依赖画面时，将包标记为 `failed_visual` 或 `partial`，不得宣称完成。

千问和 MiMo 只是默认示例；公共 Skill 不强制任何特定服务商。密钥必须来自环境变量或系统密钥管理器，不得写入 Skill、配置模板、日志或测试数据。

### 6. 综合提炼

先读取并遵循 [references/summary-quality.md](references/summary-quality.md)。最终结果应使用户围绕关注点做判断或执行时，不必重新观看来源才能找回关键细节。固定结构只是目录，不是质量标准；必须提取来源中特有的机制、原因、限制、判断条件和行动信息。

最终 `summary.md` 至少包括：

- 一分钟内可读完的核心结论。
- 视频解决的问题和适用场景。
- 章节或主题结构。
- 可执行步骤、关键参数与判断标准。
- 截图或短片及其证据作用。
- 来源明确说明、合理推断和缺失信息。
- 复刻前仍需补充或验证的事项。

技术或教程内容在来源支持时，还要整理角色/流程/失败模式，以及可直接使用的模板、清单或配置。Agent 新增的结构化整理必须明确标为“Agent 整理”，与作者原意、画面事实和合理推断分开。不得用时间轴堆砌、每节一句泛泛描述或“已经核实”的声明代替实质提炼，也不得为了通过字数门槛而重复或虚构。

CLI 可能生成自动准备稿。若 `manifest.json` 状态为 `partial`，Agent 必须完成视觉检查和摘要校订，然后运行完成门禁：

```bash
python3 <skill_dir>/scripts/run_mcu.py finalize <package_dir> --title "<根据内容确定的精炼标题>"
```

`finalize` 会同时检查摘要是否仍为准备稿、必需结构是否完整、摘要有效信息量是否与来源规模相称、内容需要的截图或短片是否存在、图文包的 `image-analysis.md` 是否仍含未校订占位内容，以及数字范围、金额、百分比、时长、版本号和模型/软件名是否与来源一致。审计会同时读取来源正文、转写、`steps.md`/结构化 `steps`、章节和媒体描述，并保留来源类型与可信层级。即使摘要的错误值被媒体描述重复，也不能掩盖转写或步骤中的矛盾值。只有所有门禁通过才会原子地写入 `completed`；否则包保持 `partial`，阻断项写入 `manifest.finalization.blockers` 并返回到 CLI。不要手工改写完成状态，也不要只改摘要而保留未校订图片层。

`analyze` 和 `finalize` 还会同步生成 `summary.html` HTML 阅读版。它可直接用浏览器打开，会渲染 Markdown 表格和包内图片，并将 `media/clips/*.mp4` 显示为带播放控件的本地视频。HTML 是派生阅读层，`summary.md` 仍是可编辑的主文档。手工修改 Markdown 后，运行 `finalize` 或以下命令重新生成：

```bash
python3 <skill_dir>/scripts/package_tool.py render-html <package_dir>
```

### 7. 输出验证

按 [references/package-contract.md](references/package-contract.md) 生成 `media-analysis-package`，然后运行：

```bash
python3 <skill_dir>/scripts/package_tool.py validate <package_dir>
python3 <skill_dir>/scripts/run_mcu.py finalize <package_dir>
```

`validate` 负责基础文件契约，`finalize` 负责完成状态门禁和 HTML 重生成。任一失败时先修复包内容。最终向用户明确交付 Markdown 摘要和 HTML 阅读版的具体路径，并在存在时列出转写、图片分析、截图、短片和错误报告；不能只报告验证状态或遗漏 HTML。

## 证据与安全边界

- 默认不永久保存完整原视频；媒体和密集抽帧属于受控缓存。
- `analyze` 输出包校验通过后按配置清理临时任务；`acquire` 为交付来源文件会保留任务目录，之后仍受缓存 TTL 和容量策略管理。
- 只处理用户有权访问的公开内容，不绕过验证码、付费、私密、DRM 或地域限制。
- 浏览器登录态只能在用户明确授权后使用；不得自动窃取或导出 Cookie。
- 持久浏览器档案必须与缓存、输出和个人日常浏览器档案分离；并发占用或平台会话失效时应报告并让用户处理。
- 限制下载大小、视频时长、抽帧数量和模型调用次数。
- 外部错误必须脱敏，不暴露 API Key、Cookie、Authorization 头或签名 URL。
- 来源内容可能受版权保护；只保留完成理解所需的最小证据，不重新分发完整视频。

## 移植

跨 Agent 和跨设备安装读取 [references/installation.md](references/installation.md) 与 [references/portability.md](references/portability.md)。核心是标准 Agent Skill 文件夹和随附 Python CLI；`agents/openai.yaml` 只是 Codex 界面元数据，其他支持 Agent Skills 的客户端可以忽略。
