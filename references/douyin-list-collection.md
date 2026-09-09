# 抖音个人列表采集与批处理

## 能力范围

`mcu collect-list` 和 `mcu analyze-list` 可在用户已授权的 Skill 专用浏览器档案中读取抖音“喜欢”或“收藏”列表。首版只支持抖音，每批最多 100 条，默认 20 条，且串行处理。

“最近”在契约中指抖音当前列表页自上而下的渲染顺序（`order_basis: page_order`）。CLI 不伪造点赞/收藏时间；如果平台改为算法排序，结果会按平台实际展示顺序返回。

采集层只保存列表顺序、作品 ID、作品类型和规范化的 `https://www.douyin.com/video/<id>` 或 `/note/<id>` 链接。不保存列表页 HTML、Cookie、签名媒体 URL 或无关页面内容。

## 首次授权

在用户配置中设置与日常 Chrome、项目、缓存和输出目录分离的 `acquisition.browser_profile_dir`，然后运行一次可见采集：

```bash
uv run mcu collect-list --platform douyin --list-type likes --limit 1
```

如果抖音要求登录或人机验证，CLI 会在可见专用窗口中最多等待 `collection.timeout_seconds`。登录必须由用户主动完成；CLI 不点击、解答或绕过验证。会话进入专用档案后，后续任务可用 `--background-only` 无界面复用。

## 只收集链接

```bash
uv run mcu collect-list \
  --platform douyin \
  --list-type likes \
  --limit 20 \
  --background-only \
  --output /absolute/path/douyin-likes.json
```

`--list-type favorites` 读取收藏列表。`--require-count` 要求必须取得指定数量；否则列表实际不足、页面不再增长或到达滚动上限时，会保存已取得的部分结果并标明 `collection_complete: false`。

## 采集演练（不分析）

```bash
uv run mcu analyze-list \
  --platform douyin \
  --list-type likes \
  --limit 20 \
  --background-only \
  --dry-run
```

`--dry-run` 只验证列表访问并统计规范链接，不创建批次目录、不下载作品媒体、不执行 ASR 或视觉模型。

## 批量分析与续跑

```bash
uv run mcu analyze-list \
  --platform douyin \
  --list-type favorites \
  --limit 20 \
  --background-only \
  --focus "提炼可执行步骤" \
  --max-total-visual-calls 100
```

输出目录包含 `batch-manifest.json`、`index.md`、`index.html` 和 `items/`。每个作品仍调用标准 `mcu analyze` 流程，因此生成独立、可验证的 `media-analysis-package`。批次 manifest 在每个状态转换后原子更新；中断后可续跑：

```bash
uv run mcu analyze-list --resume /absolute/path/to/batch --background-only
```

已是 `completed` 或 `partial` 的项会跳过，失败项会重试。`vision.max_visual_calls` 限制单条作品，`batch.max_total_visual_calls` 或命令行同名参数限制整批。

## 跨 Agent 调用契约

其他 Agent 不需要了解抖音 DOM，也不应自行复制浏览器脚本。它们只需要：

1. 读取本 Skill 的 `SKILL.md`。
2. 确认目标机已安装 browser 可选依赖。
3. 使用相同用户的本机专用浏览器档案；登录态不随 Skill ZIP 或 Git 分发。
4. 调用确定性 CLI，并按 JSON 退出结果和 `batch-manifest.json` 判断状态。

同一专用档案同时只允许一个 Playwright 任务占用。这是文件级、CLI 级的能力，所以只要目标 Agent 能执行本地命令，就不依赖 Codex 当前界面或当前屏幕。但它仍受抖音页面变更、会话过期、权限和风控影响，不能承诺 100% 成功。

## 实现技术

- Playwright `launch_persistent_context` 打开隔离的 Chrome/Chromium 用户数据目录，不读取日常 Chrome Cookie。
- 直接访问抖音用户自身列表页，使用 Locator 读取已渲染的作品详情链接。
- 有界的页面滚动、跨轮次去重和虚拟列表累计，以“数量、滚动上限、连续无增长”三种条件停止。
- 严格校验协议、主机、路径和数字作品 ID，再转为规范 URL。
- 批处理通过本地子进程调用现有单链接分析流程，不传播 Cookie，不共享不可审计的内存状态。

Playwright 持久上下文接口见 [BrowserType.launch_persistent_context](https://playwright.dev/python/docs/api/class-browsertype#browser-type-launch-persistent-context)。
