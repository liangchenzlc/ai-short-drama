# Task08 实施报告

日期：2026-11-12。基线：`72acd4a40139bde639b21ae031c039b198128b3d`。实施目录：`C:/Users/snow/.codex/worktrees/1725/ai-short-drama`。

最终结论（Fix round1）：独立审查的图片用途超长输入异常与过时文档两项反馈已修复。真实保存路径覆盖两种图片用途的首次和更新：4001/16000 字符拒绝 422，失败不落新行、不改原输入及双版本；4000 字符有效。修复轮聚焦 7 项与 API 契约 2 项通过，3 个变更 Python 静态检查通过；初次实施的 20/5/135 通过结果保留为当时证据，未在本轮重跑。

提交范围：初次实施提交 `befa39312d33bbd150517b5c687fce6d2dd10fe4`；Fix round1 以该提交为基线，修复代码和本报告由同一个后续提交交付，不重写初次提交。Task08 最终范围为 `72acd4a40139bde639b21ae031c039b198128b3d..HEAD`；修复轮范围为 `befa39312d33bbd150517b5c687fce6d2dd10fe4..HEAD`。

## 1. 交付结果

私人制作输入的持久化入口统一为工作台 Draft。新增非空 `workspace_id`、工作台与项目组合外键，以及唯一键 `(user_id, workspace_id, object_id, purpose)`。HTTP 入口仅保留：

```text
GET /projects/{project_id}/workspaces/{workspace_id}/creation-drafts/{purpose}/{object_id}
PUT /projects/{project_id}/workspaces/{workspace_id}/creation-drafts/{purpose}/{object_id}
```

`get_for_scope/save_for_scope` 按项目、工作台、用途、稳定对象的顺序接受参数，返回内部 ID 为 int 的 `UserCreationDraftRead`；HTTP 序列化继续使用现有十进制字符串契约。不存在的 GET 返回 null。首次 PUT 不提供 `row_version`，已有 Draft 的更新必须提供当前值，否则 409 `draft_version_conflict`。

成功保存总是推进 `row_version`；只有内容或保存来源版本实际变化时才推进 `draft_version`。模型可以为空；保存不创建任务、AI record、候选或制作快照，也不修改当前采用的媒体与资产事实。

## 2. 权限、归属与事务

- 对象归属使用 Asset/Shot 的真实 `project_id/workspace_id`，没有从当前工作台指针猜测旧对象归属。Shot 复用 Task09 的真实 `episode_id` 与普通读取谓词。
- 写入使用默认 `_transaction()`，在普通工作台/对象读取之前锁 Project，遵循 Task05 已验证的 MySQL RR 顺序。先确认嵌套对象有效，再检查工作台可写性。
- 归档 Draft 允许本人只读；归档写入拒绝；丢弃工作台及错误嵌套归属返回 404。
- `db/access/predicates.py` 不需要新增专用分支：Draft 有了真实 `workspace_id` 后，既有工作台可见性谓词会生效，并与已有本人谓词组合。真实 MySQL 测试覆盖本人隔离和丢弃隐藏。
- 同一工作台的视频 Asset 引用才合法；分镜图片必须属于该镜头的采用记录或图片组。个人图片媒体仍可用于私人草稿，持久化永久媒体 ID，展示签名 URL 只在读 DTO 生成。
- 首次创建视频 Draft 时，省略引用才默认使用已关联且有图片的资产；显式 `[]` 保持为空。

## 3. 唯一输入归属与消费者适配

删除 Asset 上的 `prompt/model_id/reference_media_ids`，删除 Shot 上的 `reference_media_ids/image_settings/video_prompt/video_settings`，并移除对应的 ORM、读写 schema、资产库、镜头、助手上下文/操作/撤销、采用及批次消费者的读写。分镜图片 `layout` 转入 `DraftImageSettings`；冻结时不把 layout 作为供应商参数发送。

生成受理和批次冻结继续复用 `freeze_for_generation`，按本人、实际对象与工作台校验并复制指定版本。没有从实体的旧下一次输入字段回退。显式工具请求继续使用自身输入和不可变请求快照，没有新增助手工具。

视频来源判断不再读取后来的 Draft，也不把私人 prompt/settings 纳入共享领域事实摘要。已冻结请求的 prompt、设置和引用不会因后续 Draft 保存而变化；仍保留镜头事实、被选中的主图、原生语音与已冻结引用资产实际媒体的来源检查。本次业务测试直接覆盖“后来 Draft 变化不失效旧视频请求”和“已冻结引用资产媒体变化仍被检测”。

删除旧实体参考输入服务 `GenerationReferenceService` 及其 GET/POST/DELETE 实体路由：

```text
/generation-references/{kind}/{owner_id}
/generation-references/{kind}/{owner_id}/{media_id}
```

保留现有 `POST /generation-references/uploads`、`TaskReferenceService` 和独立的供应商/画布 `StoredImageReferences`。资源删除引用检查从被删实体 JSON 列转到 Draft 的永久媒体 ID。

真实 MySQL 回归发现并修复一个实际上传归属问题：先访问项目后，会话遗留的资源范围让私人上传被写成项目媒体。`TaskReferenceService` 现在在写入口显式使用 `scope_user_id=当前本人`、`project_id=None`，上传流程和供应商产品协议未改变。

## 4. 历史记录与制作快照

- 没有修改已有任务 request/record JSON，也没有从新 Draft 补填历史记录。
- 新资产制作快照不再从实体复制私人输入：新定义为空、生成参考为空。
- 既有不可变快照里的历史 prompt、definition 和 generation_reference_ids 保留并可读取；更新资产事实和当前主图不会用新 Draft 覆盖它们。
- 当前作品核验仅比较当前入口拥有的资产事实，继续核验快照摘要和实际媒体槽位。来源摘要与不可变制作快照摘要保持各自职责。
- Task09 的旧 `script_shots`/助手阶段门禁保持；稳定生成来源和采用隔离的完整适配交由 Task13，不在本任务扩张。

## 5. RED 证据与修正过程

以下命令均从 `backend/` 执行，使用任务专用 basetemp。依赖/导入/建数错误没有计为有效业务 RED。

### 有效业务 RED

```powershell
uv run pytest tests/unit/shared/creation/test_user_creation_drafts.py -q --basetemp='../.runtime/workbench-migration/pytest-task-08-red-scope-2'
```

结果：`1 failed in 4.99s`。真实工作台、资产、分集和镜头 helper 建数后，跨工作台视频资产引用没有抛出预期 NotFound，证明旧项目级范围存在缺口。

```powershell
uv run pytest tests/unit/shared/creation/test_user_creation_drafts.py -q --basetemp='../.runtime/workbench-migration/pytest-task-08-draft-core'
```

结果：`3 failed, 8 passed in 35.80s`。其中两个有效业务失败分别为共享 Asset 仍接受私人 prompt、后来 Draft 保存错误地让旧冻结视频来源失效。另一项是测试把 `LibraryAssetRead.position` 与 `AssetRead` 比较，属于断言对象差异，已精准修正排除该字段。

```powershell
uv run python ../.runtime/workbench-migration/run_mysql.py tests/integration/shared/creation/test_workspace_drafts.py -q --basetemp='../.runtime/workbench-migration/pytest-task-08-mysql-1'
```

结果：`2 failed, 3 passed in 35.09s`。有效业务失败是私人上传实际落成项目归属，`uploaded.scope_user_id` 为 None 而非 1；另一个是建数同时设置 archived/deleted 触发已有工作台状态 CHECK，修正为先清空 archived 再设 deleted。

### 不计业务 RED 的验证修正

- 最初范围用例曾缺少工作台 created_at，修正建数后才得到上面的有效范围 RED。
- 冻结边界小组首次 `2 passed, 1 failed, 11 deselected in 14.71s`，失败为漏导入 ShotImage；补导入后对应镜头图片用例 `1 passed, 13 deselected in 4.80s`。
- 最终组第一次 `2 failed, 17 passed in 58.46s`：一个是进程已加载的旧 ShotImage 导入；另一个旧上传测试使用 `relay.example` 且未声明协议。根因调用链为 `_insert → validate_request → select_adapter → select_image_protocol → CatalogProtocolStrategy`，可信 provider 目录不接受任意转发域名。只将该测试模型配置改为受支持的 `api.openai.com`，没有改产品协议选择或放宽校验。
- 加入真实受理用例后一次 `1 failed, 19 passed in 57.64s`，因为用例给 OpenAI 图片模型传了不支持的 `1:1 + 2K` 组合。改用模型默认输出参数；保留 layout 冻结及不传供应商的断言。该用例随后单独 `1 passed, 14 deselected in 5.40s`。

## 6. 最终 GREEN 证据

### Draft、个人上传与真实受理冻结

```powershell
uv run pytest tests/unit/shared/creation/test_user_creation_drafts.py tests/unit/shared/generation/test_task_reference_upload.py -q --tb=short --basetemp='../.runtime/workbench-migration/pytest-task-08-draft-final-green'
```

结果：`20 passed in 59.08s`。

包含 15 个 Draft 用例和 5 个上传用例。覆盖无模型保存及重读、不产生工作、CAS/两个版本语义、用途与真实工作台归属、归档/丢弃、永久个人媒体及读 URL、用途设置边界、旧输入字段拒绝、图片/视频冻结、实际引用资产媒体变化、自有镜头图片、历史非空输入 JSON 保留，以及真实 `AIGenerationService.create` 的最终 prompt/请求落库、后续保存 Draft、旧幂等键重放原任务、新键携带旧草稿版本 409。

### 真实 MySQL

```powershell
uv run python ../.runtime/workbench-migration/run_mysql.py tests/integration/shared/creation/test_workspace_drafts.py -q --basetemp='../.runtime/workbench-migration/pytest-task-08-mysql-green'
```

结果：`5 passed in 34.33s`。实际验证唯一键、非空和组合 FK；同一多态对象元组在不同 Workspace 的 DB 范围独立、服务拒绝错误对象；新 Session 重新读取与本人隔离；两个独立编辑会话 CAS；归档只读/丢弃隐藏/嵌套 404 优先；个人上传加 Draft 保存不修改当前媒体与 AssetVersion。

该组在最后一次完整通过后没有再修改相关业务行为，因此没有重复运行。两个编辑者是独立 Session 顺序操作，证明版本栅栏，不宣称并发压力或锁等待验收。

### 相关回归

```powershell
uv run pytest tests/unit/standard/assets/test_asset_library.py tests/unit/standard/assets/test_asset_versions.py tests/unit/standard/storyboard/test_workspace_shots.py tests/api/shared/creation/test_standard_creation_contracts_api.py tests/api/shared/generation/test_generation_references_api.py -q --basetemp='../.runtime/workbench-migration/pytest-task-08-related-1'
```

结果：`135 passed in 327.30s`。最后通过后没有修改这些路径的业务行为，未重复执行该组。

### 静态、结构与映射

- 变更 Python（含新增 MySQL 文件）最终 `uv run ruff check`：`All checks passed!`；`uv run ruff format --check`：`47 files already formatted`。格式化仅作用于显式变更文件。
- `uv run python scripts/export_schema.py`：`Canonical SQL updated: 126 tables.`；最终 `--check`：`Canonical SQL matches current models: 126 tables.`。
- 根目录 `node scripts/test.mjs --list`：退出 0，shared.creation 18 个文件；已修复最初被删除服务路径未同步导致的映射失败。
- 根目录 `node scripts/test.mjs --scope backend --feature shared.creation --level fast --dry-run`：退出 0。这里只验证选择与映射，未当成实际测试执行。
- 根目录 `node scripts/check-quality.mjs`：`1898 个源文件，0 处已知结构问题`，124 个规模信号，其中 35 处规模增长为非阻塞提示。
- `git diff --check`：退出 0。SQL 文件仅有现有 Windows LF/CRLF 提示。

## 7. 测试边界与自查

单元测试通过现有 `generation_session` 在 SQLite 上执行真实 Service/DAO/SQL 和权限钩子；该夹具转换 ORM 类型并提供少量 MySQL 函数，不用于证明真实 MySQL FK、唯一键或锁。真实约束与跨 Session 重读在上面的随机 MySQL 测试库验证。MySQL launcher 使用既有测试管理权限创建随机 `_test` 库，没有向实际应用库执行 DDL。

上传测试使用现有内存 Storage/png 替身，覆盖媒体元数据与事务归属，不声称实际 MinIO 上传。生成受理测试真实写入 AsyncTask/AIGenerationRecord，但只排队，不调用供应商或启动 Worker。

`next_workspace` 夹具直接建立归档/丢弃/当前指针等存储事实，因为生命周期切换服务是 Task12；资产、分集和镜头均复用既有业务 helper 创建。它不冒充 Task12 生命周期验收。

最终扫描 Asset/Shot 实体的被删除字段访问与旧 schema/service 名称，现存同名输入读取归属于 Draft、明确的工具请求或不可变结果/请求数据，未保留实体 fallback。`db/access/writes.py` 的 reference_media_ids 读取属于 Draft 媒体入口校验。

没有修改源工作区、实际应用库、冻结 legacy fixture、控制器 ledger/任务勾选，也没有新增/修改任何前端文件或前端测试。没有新增框架、兼容别名、双写/双读或全局重试机制。两个用户原始 review 文档保持未跟踪且不暂存。

## 8. 后续明确交接

- **Task13**：继续完成稳定来源 schema、生成/采用全链路工作台隔离。本任务只适配删除重复输入字段所必需的冻结与真实消费者，不宣称完成该任务。
- **Task20**：现有前端 `PrivateAssetReferences`、`ShotImageCandidates` 仍调用旧 `generationReferences` wrapper。接入时使用已保留的私人上传端点，然后 PUT 工作台 Draft，保留现有 UI；最后删除成为孤儿的旧 wrapper。旧实体后端路由已经按控制器裁决退役；中间状态不部署。
- **Task14/15**：助手新工具契约与供给延期，保留当前门禁；没有用新 Draft 旁路开启旧失效能力。
- **Task17/22**：当前 ORM/规范 SQL 已更新，实际应用库仍保持 legacy，由后续离线切换统一执行，不在本任务应用迁移。

以上均为既定任务边界，不需要本任务追加授权，也不阻塞本任务提交。

## 9. 文件清单

核心 Draft：

- `backend/src/short_drama/{api/v1,dao,domain,schemas,service}/creation/drafts/drafts.py`
- `backend/src/short_drama/db/access/writes.py`

移除实体输入及现有消费者：

- `backend/src/short_drama/domain/creation/assets/management/assets.py`
- `backend/src/short_drama/domain/creation/storyboard/management/script.py`
- `backend/src/short_drama/schemas/creation/assets/management/{assets,library,version}.py`
- `backend/src/short_drama/schemas/creation/storyboard/management/storyboard.py`
- `backend/src/short_drama/service/creation/assets/images/image.py`
- `backend/src/short_drama/service/creation/assets/management/{assets,library,version}.py`
- `backend/src/short_drama/service/creation/storyboard/management/{context,storyboard}.py`
- `backend/src/short_drama/service/creation/storyboard/videos/{video_admission,video_context}.py`
- `backend/src/short_drama/service/creation/assembly/document/base.py`
- `backend/src/short_drama/service/generations/admission/context.py`
- `backend/src/short_drama/service/generations/batches/preflight.py`
- `backend/src/short_drama/service/media/image_groups/groups.py`
- `backend/src/short_drama/service/media/image_tools/adoption.py`
- `backend/src/short_drama/service/media/library/assets.py`
- `backend/src/short_drama/dao/canvas/resources/resource_deletion.py`
- `backend/src/short_drama/schemas/assistant/operations/{artifacts,standard}.py`
- `backend/src/short_drama/service/assistant/context/{attachment,context}.py`
- `backend/src/short_drama/service/assistant/operations/{media,shot_video,standard}.py`
- `backend/src/short_drama/service/assistant/undo/{media_undo,undo}.py`

参考上传与退役：

- `backend/src/short_drama/api/v1/generations/references/references.py`
- `backend/src/short_drama/service/generations/references/task_references.py`
- 删除 `backend/src/short_drama/service/generations/references/reference.py`

测试：

- `backend/tests/unit/shared/creation/test_user_creation_drafts.py`
- 新增 `backend/tests/integration/shared/creation/test_workspace_drafts.py`
- `backend/tests/unit/shared/generation/test_task_reference_upload.py`
- `backend/tests/api/shared/creation/test_standard_creation_contracts_api.py`
- `backend/tests/api/shared/generation/test_generation_references_api.py`
- `backend/tests/{unit,integration}/standard/assets/test_asset_library.py`
- `backend/tests/unit/standard/assets/test_asset_versions.py`
- `backend/tests/unit/shared/workspace/test_workspace_redesign.py`（移除仅调用已退役实体参考服务的两个旧用例及孤儿导入；其余既有用例不扩大修改）

文档与映射：

- `docs/api/README.md`
- `docs/database/README.md`
- `docs/database/schema/schema.mysql8.sql`
- `docs/data/2026-10-28-源码迁移映射.json`
- `test-map.json`
- 本报告

## 10. Fix round1：审查反馈修复

### 真实路径与根因

核对独立审查后，新增参数化真实 Service 测试：素材图/分镜图 × 首次保存/更新，共四种情形。对象通过现有业务 helper 创建，未替换事务、scope 或 DAO。用例要求超长保存抛出 `WorkflowError(status_code=422, code=invalid_creation_draft)`；首次失败后 Draft 不存在，更新失败后完整 Read DTO（包括原输入、row_version、draft_version）与之前一致。随后验证 4000 字符仍能保存。

```powershell
uv run pytest tests/unit/shared/creation/test_user_creation_drafts.py -k image_draft_save_rejects_overlong_input -q --tb=short --basetemp='../.runtime/workbench-migration/pytest-task-08-fix1-red'
```

有效 RED：`4 failed, 15 deselected in 14.50s`。四种情形均在真实 `save_for_scope` 的 `UserCreationDraftCreate.model_validate(merged)` 处抛出普通 Pydantic ValidationError，而非预期 WorkflowError。这是业务路径失败，不是建数、导入或替身问题。

公开 Save schema 允许最多 16000 字符，内部 Create 的图片用途 validator 却在既有业务 `_validate_content` 前抛错。`main.py` 注册的是 BusinessError 和 RequestValidationError 处理器；普通内部 ValidationError 不受它们处理。既有 BusinessError 处理器原样使用 `exc.status_code`，所以真实 Service 产生的 WorkflowError 422 会按现有 HTTP 映射返回 422；没有修改 main 或新增全局异常兜底。

### 最小修复

- 删除内部 `UserCreationDraftCreate.prompt_limit` 与孤儿 model_validator 导入。用途长度仍只由现有 `_validate_content` 校验；16000 的通用请求/schema 上限保留。
- 移除 API 契约替身直接调用 `_validate_content` 的做法，以及依赖该替身宣称验证图片用途长度的断言。API 用例继续验证路由、ID、请求枚举和通用长度上限；实际用途长度由上面的真实保存用例覆盖。
- 改正文档中错误的“私人视频输入与 duration_ms 不参与生成”和“素材图仍合并参考”表述：私人视频输入是当次补充提示词，Draft duration_ms 决定当次生成时长，缺省沿用镜头时长且不回写预期时长；私人图片参考来自冻结 Draft 的显式列表。私人设置与共享事实摘要的职责分别说明。

### GREEN 与检查

```powershell
uv run pytest tests/unit/shared/creation/test_user_creation_drafts.py -k 'image_draft_save_rejects_overlong_input or purpose_settings or put_requires_current_row_version' tests/api/shared/creation/test_standard_creation_contracts_api.py -q --tb=short --basetemp='../.runtime/workbench-migration/pytest-task-08-fix1-green'
```

结果：`7 passed, 14 deselected in 46.82s`。选中四个新真实保存用例、两个既有用途设置用例和一个既有双版本/CAS 用例。API 文件在这条命令中受 `-k` 过滤，另执行下列命令，而不将 deselected 算通过。

```powershell
uv run pytest tests/api/shared/creation/test_standard_creation_contracts_api.py -q --tb=short --basetemp='../.runtime/workbench-migration/pytest-task-08-fix1-api'
```

结果：`2 passed in 20.59s`。

```powershell
uv run ruff check src/short_drama/schemas/creation/drafts/drafts.py tests/unit/shared/creation/test_user_creation_drafts.py tests/api/shared/creation/test_standard_creation_contracts_api.py
uv run ruff format --check src/short_drama/schemas/creation/drafts/drafts.py tests/unit/shared/creation/test_user_creation_drafts.py tests/api/shared/creation/test_standard_creation_contracts_api.py
```

结果：`All checks passed!`、`3 files already formatted`。本轮没有 ORM/DDL 变更，没有理由重跑既有 MySQL 5 项、相关 135 项或完整 20 项组。测试仍沿用真实 Service + SQLite 的本地行为边界；HTTP 422 处理器映射通过现有 main.py 的源码核验，不宣称新增真实数据库 HTTP 端到端验收。

本轮变更仅含 Draft schema、真实 Service 单元测试、API 契约测试、API 文档和本报告。无供应商、权限框架、前端、实际应用库或原工作区改动；未派生 reviewer，交回控制器 scoped 复核。
