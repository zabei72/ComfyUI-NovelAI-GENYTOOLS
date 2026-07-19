# NovelAI GENYTOOLS 全功能总览工作流

## 安全运行
- API 凭证只从 ComfyUI 本机设置读取，不进入工作流。
- 所有红色 Preview 节点默认 Never。
- 每次只启用一个目标预览，避免并发触发多个付费请求。
- 最大 Anlas 为 0 表示不限，首次测试建议填正数。

## 功能区
1. 模型与积分。
2. 正负提示词、拼接、Prompt Chunks、随机化和文字渲染。
3. 核心／高级采样参数。
4. 角色分区、Vibe 文件、图片 Vibe、精准参考。
5. 四种文生图管线。
6. 图生图与 Inpaint。
7. Enhance 与 Variations。
8. 分块放大。
9. Director Tools。
10. 官方放大、标签建议、PNG 元数据读取。

## 限制
- Vibe 与精准参考互斥。
- 角色分区仅支持 V4/V4.5，最多六个角色。
- 精准参考仅支持 V4.5。
- Inpaint 白色遮罩重绘，黑色保留。
