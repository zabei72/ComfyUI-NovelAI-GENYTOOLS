# ComfyUI-NovelAI-GENYTOOLS 3.0.2

把 NovelAI 当前图像生成能力接入 ComfyUI，并采用类似 `Checkpoint Loader → LoRA → KSampler` 的模块化设计。

## 3.0.2：V5 Opus 免费额度显示

- “NAI 模型加载器”选择 V5 精选版或 V5 完整版时，会显示 Opus 免费生成额度、估算剩余张数和每日恢复速度；切回 V4.5/V4/V3 时自动隐藏并收起。
- 额度字段与估算公式对齐 NovelAI 当前网页：普通分辨率、最多 28 Steps 的 V5 生成使用该免费额度；额度耗尽后继续生成会消耗 Anlas。

## 3.0.1：新版 Upscale 与 Enhance 对齐

- 独立 Upscale 已切换到官网当前的 V5 Curated 固定 2× 模型与 `image.novelai.net` 接口，不再发送已废弃的 2×/4×参数。
- Upscale 费用按输入像素显示：≤1,048,576 为 1 Anlas，之后三档为 2/3/4 Anlas，最大输入为 3,145,728 像素。
- Enhance 对齐官网的 1×、1.5×、2×、Max✨，简化强度默认改为 Magnitude 2；普通 Enhance 自动加入官网的模糊/旧放大抑制提示，Max✨不加入。
- 旧工作流里的官方 4×选择仍可加载，但执行时会明确迁移到官网当前固定 2×。

## 3.0.0：NovelAI Diffusion V5

- 新增 **NAI Diffusion V5 Curated / V5 Full**，新工作流默认使用 V5 Curated；V5 默认 Guidance 为 7、请求参数版本为 4。
- 对齐官网 V5 的 Standard / Light / 关闭质量标签，以及 Anime / Furry 数据集模式。
- 新增 **透明背景**，按官方字段发送透明提示并保留返回 PNG 的 RGBA Alpha 通道；“NAI 图片保存器”不会再丢弃透明度。
- 角色分区从 V4 的最多 6 人、5×5 格子升级为 V5 的最多 32 人、连续自由坐标；旧工作流坐标仍可读取。
- 对双引号、弯引号、日文引号与单引号文字自动生成官网 V5 `teXt:` 文本块，并保持已手写文本块不重复处理。
- Enhance 节点新增 V5 **Max✨** 模式，对齐 `upscaled_enhance` 请求。
- V5 Full 使用 V5 Full Inpainting；V5 Curated 按官网当前行为回退到 V4.5 Curated Inpainting，因此该模式下最多保留 6 个角色。
- 官网当前尚未向 V5 开放 Vibe 与精准参考，插件会在任何付费请求之前给出中文错误，不会静默丢弃参数。

官方发布说明：[Image Generation: NovelAI Diffusion V5 is Here](https://journal.novelai.net/image-generation-novelai-diffusion-v5-is-here-c2df7c6b8d2d/)

## 2.7.4 局部重绘官方兼容修复

- 对齐 NovelAI 当前生产前端：Inpaint 请求使用专用 Inpainting 模型、`NativeInfillingRequest`，并固定服务端 `add_original_image=false`。
- V4/V4.5 的局部重绘强度现在按官方结构发送为 `inpaintImg2ImgStrength` 与 `img2img.strength`，不再只发送会被忽略的普通 Img2Img 强度。
- 遮罩按官网流程对齐到 1/8 潜空间网格并使用 155/255 阈值；空遮罩会在付费请求前明确报错。
- 生成后按官网的“潜空间膨胀 4 格 → 8 倍回放 → 软遮罩回贴”保留未遮罩原图，不再使用 2.7.3 的自定义边界色彩校正。
- 官方默认：遮罩额外扩张 0px、回贴软化 20px；旧工作流保持可加载。

## 2.7.3 修复

- 局部重绘边缘保护改为按分辨率自适应羽化，并在过渡带进行低频色彩匹配，抑制脸部/手部重绘后的彩色边框和补丁轮廓。
- 角色分区编辑器在窗口捕获阶段接管编辑器区域内的滚轮，避免 ComfyUI 新前端把滚轮用于画布缩放；增加常驻滚动条及 PageUp/PageDown/方向键滚动。
- 保留框体高度与内容缩放按钮，并在节点删除时清理滚轮监听器。
## 2.7.2 修复

- 旧版说明：2.7.2 当时的官方放大输入限制为总像素判断；3.0.1 已继续同步到新版 3,145,728 像素上限与分档计费。
## 2.7.1 修复

- Director Tools 请求已同步 NovelAI 当前生产前端：使用 JSON Base64 图片、显式宽高和官方像素预算，不再使用旧 multipart 图片字段。
- 修正“修改表情”的强度参数为当前 `defry` 字段。
- 覆盖移除背景、清理杂物、提取线稿、转换草图、自动上色和修改表情。
## 安装

1. 将整个目录复制到 `ComfyUI/custom_nodes/ComfyUI-NovelAI-GENYTOOLS`。
2. 安装 `requirements.txt`。
3. 重启 ComfyUI。
4. 打开 `设置 → NovelAI 2.0：Persistent API Token`，填写从 NovelAI 账户设置生成的 Token。

Token 只同步到当前 ComfyUI 后端内存，并按 ComfyUI 设置策略保存在本机。Token 不会进入节点、工作流 JSON、生成图片元数据、日志或错误文本。

## 推荐工作流

```text
NAI 模型加载器 ───────────────┐
                              ├→ NAI 角色分区编辑器 ─→ NAI 文生图采样器 → Preview/Save
NAI 核心参数 ───────┬─────────┘
                    └───────────────────────────────→ 采样器
NAI 高级参数 ───────────────────────────────────────→ 采样器
NAI 正面提示词 ─────────────────────────────────────→ 采样器
NAI 负面提示词 ─────────────────────────────────────→ 采样器
```

示例工作流：`examples/NovelAI_角色分区文生图.json`。

## 主要节点

### 模型与参数

- **NAI 模型加载器**：选择 V5 Full/Curated、V4.5 Full/Curated、V4 Full/Curated、Anime V3、Furry V3，输出 `NAI_PIPE`。节点卡片可刷新订阅等级和 Anlas 余额。
- **NAI 核心参数**：分辨率、宽高、Steps、Guidance、采样器和噪声计划。
- **NAI 高级参数**：CFG Rescale/Delay、Decrisper、SMEA、动态阈值、质量标签预设、透明背景、不良内容预设、数据集模式和返回格式。
- 所有数值控件都支持拖动调节和点击输入精确数值。

### 提示词

- **NAI 正面提示词**输出 `NAI_POSITIVE_PROMPT`。
- **NAI 负面提示词**输出 `NAI_NEGATIVE_PROMPT`。
- 两种端口不能接反，并分别提供拼接和提示词处理器。
- 处理器支持固定 Seed 随机化、嵌套本地 Prompt Chunks 和文本渲染片段。

### 角色分区

- V5 与 V4/V4.5 可用；V5 最多 32 个角色，V4/V4.5 最多 6 个角色。
- 每个角色包含正面提示词、负面提示词、启用、AI决定位置、复制、删除和顺序调整。
- V5 手动位置使用连续自由坐标；V4/V4.5 仍会按官方兼容规则量化为 5×5 格子中心。
- 网格外框从连接的核心参数读取宽高，自动显示横图、竖图或方图比例。
- 角色配置保存在工作流中，但不包含 Token。

### Vibe 与精准参考

- **NAI Vibe 文件加载器**像 LoRA 节点一样接收并继续输出 `NAI_PIPE`。
- 点击节点内“上传 Vibe 文件”，可选择 `.naiv4vibe` 或 `.naiv4vibeBundle`；上传后会出现在历史下拉。
- 支持 JSON、MessagePack 和 ZIP 容器，Bundle 可全部应用或通过名称/序号选择。
- **NAI 图片 Vibe 编码器**按图片、遮罩、模型和 Information Extracted 缓存编码。
- 最多 16 个 Vibe；超过 4 个时 NovelAI 可能收取额外费用。
- **NAI 精准参考应用器**仅支持 V4.5，且不能与 Vibe 同时使用。

2.5.1 修正：

- 所有 Vibe 强度控件统一限制为 -1～1；后端同步硬校验，旧工作流中的越界值会在请求前给出中文错误。

2.5 新增与修正：

- 所有 NAI 生成采样器与变体节点统一限制为 `1–4` 张；第 5 张会在发送请求前拒绝。
- **NAI 图片 Vibe 编码器**是主要入口：付费编码、加入 `NAI_PIPE`、缓存，并在成功后提供浏览器下载按钮。
- **NAI Vibe 文件保存器**接收任意 Vibe 节点输出的 `NAI_PIPE`；单个保存为 `.naiv4vibe`，多个自动保存为 `.naiv4vibeBundle`，不消耗 Anlas。
- **NAI 图片转 Vibe 文件**标记为旧版兼容节点；新工作流使用“图片 Vibe 编码器 → Vibe 文件保存器”。
- 修复新版 ComfyUI 将 `queuePrompt()` 成功的空返回值误判为“未接受执行”，并修正 Vibe 下载路由绑定。

2.2 新增与修正：

- Vibe 文件加载器和精准参考应用器都可按 `NAI_PIPE → NAI_PIPE` 连续串联；Vibe 与精准参考仍互斥。
- 图片 Vibe 的 Information Extracted 默认值为 `0.7`。
- **NAI 图片转 Vibe 文件**仅用于旧工作流兼容；新工作流请使用编码器和文件保存器。
- **NAI 图片 Vibe 编码器**同样使用付费确认按钮；缓存未命中时不会再由普通 Queue 静默扣费。
- 付费按钮签发的是 120 秒内有效、使用一次即失效的后端授权；从历史记录重跑无法复用授权再次扣费。
- 多模型 Vibe 文件会严格选择当前模型对应的编码；缺少匹配编码时在调用 API 前报中文错误。
- 缓存命中不会再次请求编码；图片、模型、遮罩或提取信息变化后才需要新编码。
- 导出文件使用官网 `novelai-vibe-transfer` v1 JSON 结构，包含原图、缩略图和编码，可重新导入 NovelAI 官网。
- 有内嵌图片的 Vibe/Bundle 会在节点执行后使用 ComfyUI 原生图片预览；纯 encoding 文件无法还原原图。
- 超过 4 个 Vibe 后，官网当前每增加一个、每张生成额外 2 Anlas；精准参考当前每个参考、每张生成额外 5 Anlas。
- 多个精准角色参考会融合特征；若要指定画面中不同人物，应使用角色分区编辑器。

### 生成

- **NAI 文生图采样器**
- **NAI 图生图采样器**
- **NAI 局部重绘采样器**

三者统一接收模型管线、正负提示词、核心参数、高级参数、Seed、生成张数和费用上限。

- 一次可请求 1–4 张（NovelAI 官方单次上限），输出标准 ComfyUI `IMAGE` 批次。
- `max_anlas=0` 表示不限制；填写正数后会先调用官方价格接口，超过上限不会发送生图请求。
- 如果设置了正数上限但无法取得官方价格，请求也会停止。
- 输出实际 Seed 列表和费用/余额统计。

### 图像工具

包含 Enhance、Variations、移除背景、清理杂物、线稿、草图、自动上色、修改表情、新版官方固定 2× 放大、标签建议和图片元数据读取。

#### NAI 图片保存器（2.6 新增）

- 直接连接采样器的 `IMAGE`、`实际Seed列表`，以及生成时使用的模型管线、正负提示词、核心/高级参数。
- 保存为真正的 PNG 或 WebP；选择“跟随高级参数”时读取高级参数卡的 `image_format`。
- 写入 NovelAI 图片使用的 `Description`、`Software`、`Source`、`Generation time`、`Comment` 字段；`Comment` 包含提示词、UC、Seed、采样器、角色分区、Vibe 参数和生成类型。
- PNG 使用 iTXt；WebP 使用 EXIF 与 XMP 携带相同数据。本包的“NAI 图片元数据读取”可读取两种格式。
- `include_comfy_workflow` 默认关闭，保持纯 NAI 风格元数据；开启时仅 PNG 额外写入 ComfyUI 工作流。
- 本地重新编码无法获得 NovelAI 服务器签发的 `signed_hash`，保存器不会伪造该签名。若必须保留官网原始签名，只能保留 NovelAI API 返回的原始文件字节，不能经过 ComfyUI IMAGE 重新编码。

### 批量任务与XY参数对比（2.7 新增）

#### 同风格批量文生图

```text
NAI 正/负提示词 → NAI 批量提示词任务列表 ─┐
NAI 模型管线 + 核心/高级参数 ─────────────┼→ NAI 批量文生图任务 → IMAGE批次
```

- 任务列表每行一个变化内容，可写 `名称::提示词`。
- 正面模板使用 `{base}` 表示固定画风提示词、`{item}` 表示当前任务行。
- 执行器严格让每次请求的 `n_samples=1`，逐项串行生成，不使用 NovelAI 单次多图。
- Seed支持递增、全部固定、根据任务文本稳定派生；后者在调整任务顺序后仍能保持同一提示词的Seed。
- `start_task/max_tasks` 可分段运行大任务；默认缓存每项完成结果，中断或失败后重跑只补缺失项。
- `max_total_anlas` 是整次任务上限；设置正数后，价格未知或累计即将超限都会在下一张发送前停止。
- `request_delay` 控制实际API请求间隔，缓存命中不等待。

示例：`examples/NovelAI_同风格批量文生图.json`。

#### XY参数对比图

- 使用两个“NAI XY轴参数”节点定义横轴和纵轴，每轴1–6个值，最多生成6×6组合。
- 每个单元格固定生成1张，支持Seed、Steps、Guidance、CFG、采样器、噪声调度、模型、宽高、提示词后缀、Vibe和精准参考参数。
- 输出带横纵轴标签的拼图，以及统一尺寸的单元格预览批次。
- `preview_max_edge` 只缩放本地拼图预览，不会改变发给NovelAI的生成分辨率。
- 同样支持总费用上限、串行请求、逐格缓存和中断续跑。

示例：`examples/NovelAI_横纵轴参数对比图.json`。

### 分块放大

**NAI 模块化分块放大**直接接收 `NAI_PIPE`、正负提示词和两类参数卡，保留：

- 自定义图块尺寸与上下文重叠
- 二维余弦融合
- 稳定派生 Seed
- 中断恢复缓存
- 彩色噪点抑制

## 模型兼容规则

- V5：最多 32 个角色、自由定位、透明背景、自动文字块、Max Enhance；暂不支持 Vibe 与精准参考。
- V5 Full 使用原生 V5 Inpainting；V5 Curated 当前回退 V4.5 Curated Inpainting，局部重绘最多 6 个角色。
- V4.5：角色分区、Vibe、精准参考。
- V4：角色分区、Vibe，不支持精准参考。
- V3：Vibe、SMEA、SMEA DYN、动态阈值和 Prompt Mixing，不支持角色分区与精准参考。
- 不兼容组合会给出中文错误；不会静默忽略参数或自动更换模型。
- Vibe 与精准参考互斥。

## 本地文件与缓存

上传的 Vibe 位于 ComfyUI 输入目录的 `novelai_vibes` 子目录。单文件限制为 128 MB，只接受官方扩展名，并在保存前检查容器与编码数据。

分块和图片 Vibe 缓存继续位于 ComfyUI 用户目录下的 `novelai_tiled_upscale`。

## 测试

```powershell
python -B -m unittest discover -s tests -p "test_*.py" -v
```

测试使用模拟客户端，不消耗 Anlas。插件不会自行执行真实生图请求；只有用户运行采样器时才会调用 NovelAI。

## 版本与范围

- 版本：3.0.2
- 官方功能基线：2026-08-22（NovelAI Diffusion V5 上线版）
- 网页画布和临时历史由 ComfyUI 的 IMAGE/MASK、队列、Preview 和 Save 节点替代。
- 1.0 大型参数节点不再注册，旧工作流需要按 2.0 模块化结构重新搭建。

License: MIT

