# 13 · 双工作台工具链与 LibTV 横向泳道 DAG 画布落地 SOP

本手册用于**全程平台操作**。核心原则：创作方法论、分镜标准与长提示词规范在两个工作台完全一致，但**落盘形态、实时模型探测与空间可视化组织**必须严格匹配当前模式（`standard` 短剧工作台 vs `infinite_canvas` 无限画布）。

---

## 一、开工前必做：目标与实时模型探测（绝不瞎猜模型与版本号）

收到创作请求后，第一步永远先查清现场：
1. 调用 `runtime__describe_creation_target`：获取 `mode`（`standard` / `infinite_canvas`）、`project_id`、`workspace_id` / `canvas_id`、**用户当前已配置的生图 / 生视频 / 音频模型目录**（含 `model_config_id`、`row_version`、`model_key`、`interface_type`）以及已有主体/节点版本号。
   - 根据实际返回的模型自动匹配 `references/09`（生图方言）与 `references/12`（生视频方言）；若配置了多款同类模型且用户未指明，在一次 `runtime__ask_user` 中请用户选定。
2. 若工作台或画布已有内容：
   - 标准模式调用 `workbench__read_standard_workspace` / `runtime__read_selected_subjects`；
   - 画布模式调用 `runtime__read_selected_subjects` / `runtime__describe_creation_target` 摸清现有节点坐标与版本，绝不重叠或静默覆盖用户心血。
3. 按需调用 `runtime__enable_tools` 一次性开启所需写/媒体工具（`workbench__edit_standard_*`、`workbench__save_generation_settings`、`workbench__apply_canvas_patch`、`workbench__submit_generation_batch`、`workbench__extract_video_frame`、`workbench__read_image_content`、`runtime__wait_generation` 等）。

---

## 二、短剧工作台（`standard`）全流程原子落盘 SOP

| 阶段 | 调用工具 | 核心落盘动作与硬规则 |
|---|---|---|
| **Stage 0–2 企划与剧本** | `workbench__edit_standard_writing`<br>`workbench__edit_standard_assets`（前置人物圣经） | ① `save_workspace_settings` 锁画幅/体裁/风格卡；② `update_story_document` 严格按四字段单源契约落盘（`logline` 一句话合同与情绪契约、`synopsis` 全剧宏观梗概禁碎动作、`world_background` 六栏规则卡+排雷、`global_outline` 6×6 回合表+文末热冷四台账）；③ **先调 `create_subject(kind="character")` 把戏剧圣经五件套写入 `summary`**；④ `create_episode`/`update_episode` 先填 10 项写前契约卡到 `outline`，再写纯净可拍 `script`，写完逐条回核并**同事务回写 `global_outline` 热台账**。 |
| **Stage 3A Wave 1 根资产（16:9 宫格）** | `workbench__edit_standard_assets`<br>`workbench__save_generation_settings`<br>`workbench__submit_generation_batch`<br>`runtime__wait_generation`<br>`runtime__update_plan`<br>`workbench__read_image_content`<br>`workbench__set_image_group_primary` | ① 先过《角色差异矩阵》与 75% 防撞脸门，并排好 **Wave 1（无依赖）→ Wave 2（有引用依赖）** 拓扑顺序；<br>② **所有资产默认 `aspect="16:9"`**，直接写入完整宫格提示词（不叠加冲突 `preset_id`）：**人物四宫格（方案A）**、**道具四宫格**、**场景五宫格**（9宫格 2K/4K 选配）；<br>③ 先只提交 Wave 1 根资产 → `wait_generation` 返回后**第一步先调 `runtime__update_plan` 推进计划状态** → **每轮仅读 3–4 张图分批 `read_image_content`（先 `detail="low"` 扫全批，防超 4 MiB 单轮像素上限）** → 确认全部主图已采用。 |
| **Stage 3B Wave 2 派生与联动资产** | `workbench__edit_standard_assets`<br>`workbench__save_generation_settings`<br>`workbench__submit_generation_batch` | **必须等被引用的 Wave 1 资产全部设为主图后再写入 Wave 2 设置**（否则后端报 `422 asset_reference_missing`）：在 `save_generation_settings` 传入 **`reference_asset_ids=[Wave1资产ID...]`，顺序严格对齐提示词 `@图片1/@图片2`**；角色变体保持 16:9 四宫格并只写 8 字段增量 → 提交生成 → `wait_generation` → `update_plan` → 分批实检设主图。 |
| **Stage 4 剧本拆解分镜脚本** | `workbench__edit_standard_storyboard` | 先按 `references/07`、`08` 完成导演解读、认图站位与专项场面设计；`create_shot` / `update_shot` 写入**完整八列纯净分镜脚本**（镜号/景别焦段/机位运镜/构图/光影/画面主体/起止态/声画/衔接），用 `set_shot_assets` 仅绑定**本景别真正入画**的资产。**分镜脚本绝不塞入生图或生视频模板废话。** |
| **Stage 5 分镜关键帧生图** | `workbench__save_generation_settings`<br>`workbench__submit_generation_batch`<br>`runtime__wait_generation`<br>`workbench__read_image_content` | 用 `save_generation_settings(purpose="storyboard_image")` 按 `references/09` 长模板写入单快门静态关键帧词（电影海报模式、1–2 英雄参考 + 对应方向空景 + 末位挂同场定调图 `reference_media_ids`）→ 提交生图 → 实检像素 → 设主图。 |
| **Stage 6 分镜视频与尾帧接力** | `workbench__save_generation_settings`<br>`workbench__submit_generation_batch`<br>`runtime__wait_generation`<br>`workbench__extract_video_frame`<br>`workbench__read_image_content` | **两步硬约束（严禁跳过视频词或误用 `target_kind="shot"`！）**：<br>① **先逐镜落盘视频提示词**：按 `references/11` + `references/12` 编译为用户当前目标视频模型方言，调 **`workbench__save_generation_settings(purpose="storyboard_video", object_id=shot_id, values={"input_text": 视频提示词, "model_config_id": 视频模型ID, "video_settings": {...}})`**，拿到 `settings_version`；<br>② **再以 `target_kind="shot_video"` 提交**（**绝不可传 `target_kind="shot"`，那是分镜图！**），直接传 `expected_settings_version` 复用已保存提示词与模型：<br>• **通道 A（首帧 I2V / 首尾帧 FLF / 尾帧接力）**：`target_kind="shot_video"` + `expected_settings_version` + **`first_frame_media_id`**（+ 可选 `last_frame_media_id`、`duration_ms`、`resolution`），`reference_media_ids` 留空；<br>• **尾帧提取闭环**：上镜完成后调 `workbench__extract_video_frame(source_kind="shot_video", shot_id=..., frame_position="last", offset_ms=80)` → 调 `workbench__read_image_content(target_kind="project_media", target_id=media_id, media_id=media_id)` 实检像素 → 链深 ≤2–3 传给下镜 `first_frame_media_id`，触顶则切通道 B 带基础母图重锚；<br>• **通道 B（多参考 R2V / 多镜容器）**：`target_kind="shot_video"` + `expected_settings_version` + **`reference_media_ids`**（严禁同传 `first_frame_media_id`），提示词 `@图片N` 顺序严格对齐。<br>③ **回执与错误诚实核验**：提交后必核 `target_kind == "shot_video"` 与 `media_kind == "video"`；若失败（如 `provider_endpoint` / `HTTP 404`），原样汇报错误码与 `provider_code` 并提示用户核对视频模型配置，绝不拿分镜图冒充视频！ |

---

## 三、无限画布（`infinite_canvas`）：LibTV 对标六列横向泳道 DAG 树规范

在无限画布中，**严禁把节点堆成一团无连线散点**。必须通过 `workbench__apply_canvas_patch`（`create_node` + `connect_nodes` + 必要时 `move_node` 精细对齐）构建清晰直观、血缘可追溯的 **六列横向分阶段泳道 DAG 树**：

### 1. 六列横向泳道坐标、节点命名与血缘连线
- **X 轴分阶段从左到右推进**（列间距 `900px`，同列严格对齐 `x` 坐标）；
- **Y 轴同类节点垂直整齐排布**（文本节点间距 `420px`，16:9 媒体节点间距 `500px`，零遮挡、连线清爽不交叉）。

| 泳道列 | 推荐 X 坐标 | 节点类型 | 标准标题前缀 | 连线来源（`fromNodeId`） |
|---|---|---|---|---|
| **泳道 1 · 企划与剧本** | `x = 0` | `text` | `01 企划与前置锁`<br>`02 风格与导演卡`<br>`03 第N集剧本` | 根节点链（`01 → 02 → 03`） |
| **泳道 2 · Wave 1 基础形态 16:9 宫格母图** | `x = 900` | `image` | `[角色四宫格] 林晚 · 基础态`<br>`[场景五宫格] 客厅 · 普通态`<br>`[道具四宫格] 存折 · 完好态` | 来自 `02 风格与导演卡` / `03 剧本` |
| **泳道 3 · Wave 2 派生与联动变体** | `x = 1800` | `image` | `[角色四宫格·变体] 林晚 · 夜班雨衣`<br>`[场景五宫格·变体] 客厅 · 停电夜雨`<br>`[道具四宫格·变体] 纸团 · 封口态` | **强制等泳道 2 出图后再连线生成！**（星型回溯血缘一目了然） |
| **泳道 4 · 逐镜分镜脚本** | `x = 2700` | `text` | `[分镜脚本] 镜01 · 推门对峙(4s)`<br>`[分镜脚本] 镜02 · 拍桌亮证(5s)` | 来自 `03 剧本`（按稳定镜号自上而下排成一列） |
| **泳道 5 · 关键帧 / 宫格故事板** | `x = 3600` | `image` | `[首帧] 镜01 · 推门瞬间`<br>`[定调图] 场1 · 光影锚`<br>`[故事板] 组01 · 镜01-03宫格` | 连线自 **对应分镜脚本** + **本镜引用的泳道 2/3 单图资产节点**（+ 定调图） |
| **泳道 6 · 分镜视频 & 尾帧接力** | `x = 4500+` | `video`<br>（+ 抽出 `image`） | `[视频·I2V] 镜01 (4s)`<br>`[视频·R2V] 组01 (15s)`<br>`镜01 · 尾帧`（自动生成） | 连线自 **泳道 5 首帧**（通道 A）或 **泳道 2/3/5 单图多参考节点**（通道 B）；尾帧接力调 `extract_video_frame(create_canvas_node=true)` 自动在右侧建图节点并连线 `镜01视频 → 镜01尾帧 → 镜02视频`！ |

### 2. 画布连线与生图/生视频硬一致性规则
1. **先绑用户真实模型，再连线生图/生视频**：
   - 在 `create_node` / `update_node` 接入上游媒体连线前，**必须先把从 `runtime__describe_creation_target` 查到的目标 `model_config_id` 写入节点 `values.model_config_id`**，避免后端 `check_canvas_inputs` 拦截未绑模型的连线。
   - 节点 `settings` 写齐：`size`（`9:16`/`16:9`）、`seconds`（如 `"5"`/`"15"`）、`vquality`（如 `"720p"`/`"1080p"`）、`videoGenerateAudio`（`true`/`false`，视目标模型音频能力而定）。
2. **画布媒体生成精准双通道**：
   - **资产变体 / 关键帧（`media_kind="image"`）**：`reference_media_ids` 按视觉权重排序传入上游母图/单图 `media_id`（英雄参考放首位；勿将低分九宫格原图直接无裁剪硬塞）。
   - **通道 A 首帧 / 首尾帧视频（`media_kind="video"`）**：传 `first_frame_media_id`（+ 可选 `last_frame_media_id`），`video_operation="image_to_video"`，`reference_media_ids=[]`。
   - **通道 B 多参考 R2V 视频（`media_kind="video"`）**：传 `video_operation="reference_to_video"` + `reference_media_ids=[...]`（与节点连线与目标模型方言标签严格一一对应），不传 `first_frame_media_id`。
3. **画布尾帧无缝落点**：
   - 调 `workbench__extract_video_frame(project_id, source_kind="canvas_node", canvas_id, node_id=<上镜video节点>, frame_position="last", offset_ms=80, create_canvas_node=true)` → 立即调 `workbench__read_image_content(target_kind="canvas_node", ...)` 实检像素 → 用 `apply_canvas_patch` 把新尾帧节点 `connect_nodes` 接到下一镜节点再提交生成！

---

## 四、批次控制、看图节流、计划同步与状态诚实纪律

1. **小批试水与波次顺序**：多集项目先精做第 1 集（或前 3–6 个核心镜）跑通全链路；资产严格按 **Wave 1 → Wave 2** 拓扑顺序提交，严禁在同批里让 Wave 2 引用尚无主图的 Wave 1 资产。
2. **等待恢复后立即更新计划**：每次 `runtime__wait_generation` 返回结果后，**第一步先调 `runtime__update_plan`** 将“等待生成”标记为 `done`、将“视觉核验”标为 `in_progress`，避免界面停留在旧步骤误导用户。
3. **分批看图防 4 MiB 像素预算超限**：批量验图调用 `workbench__read_image_content` 时，**每轮严格控制 3–4 张图并发**（先用 `detail="low"` 扫全批构图与穿帮，仅对疑似瑕疵图单独 `detail="high"` 复查），避免单轮一口气读 10 张 2K 图触发 `agent_resource_too_large` 与数据库锁竞争。
4. **扣费前明示清单 & 中断续跑**：提交 `submit_generation_batch` 前向用户明示对象、张数/段数、模型与通道；中断续跑先查 `runtime__read_operation_receipt` 与 `workbench__get_generation_status`，复用已成功产物。
5. **严格区分四态，绝不虚报**：`prepared`（提示词落盘未提交）≠ `submitted`（已受理排队中）≠ `generated`（文件已返回未查验像素）≠ `visually_accepted`（已实调 `read_image_content` 验图通过）。
