# 工作台生命周期

`P=/api/v1/projects/{project_id}`，`W=P/workspaces/{workspace_id}`。仅用于普通创作项目，沿用项目所有者、Cookie、Origin 和 CSRF 校验。ID 与并发版本输出十进制字符串，输入复用 Identifier；请求拒绝未声明字段。

| 方法 | 路径 | 输入／结果 |
| --- | --- | --- |
| GET | `P/workspaces` | `offset=0,limit=20`，limit 最大100；返回归档记录分页 |
| POST | `P/workspaces` | 必填 Idempotency-Key 及下方四个字段；首次201、重放200 |
| POST | `W/restore` | `{project_row_version,active_workspace_id}`，200 |

新建输入：

```json
{
  "project_row_version": "3",
  "active_workspace_id": "360000000000000001",
  "settings_row_version": "2",
  "archive_current": true
}
```

三个版本必须对应已读取的项目、当前工作台与已保存设置。`archive_current` 必须明确为布尔值；true 归档旧工作台，false 丢弃旧工作台。两者均新建不同身份的工作台，只逐字段复制已保存设置和 source_text，保留显式 null；新设置、故事和分集集合版本从1开始，故事内容与各创作集合为空，不预建实际分集。打开／取消提示框、保存设置均不触发切换。

切换响应为 `{project:ProjectRead,workspace:WorkspaceRead}`；project 返回最新 row_version、active_workspace_id 与 `capabilities:{edit:true}`，cover_url 在此响应中为 null，未装配封面签名；切换后重读 Project GET 获取当前封面。工作台含 id、project_id、sequence、episodes_version、archived_at、deleted_at 和可信操作审计。时间为 UTC ISO 8601。

幂等摘要包含全部请求字段，含 archive_current。同键同参返回原创建的 workspace 和最新 project，绝不再次切换：该 workspace 后来归档时仍可返回，project.active_workspace_id 仍指向实际当前工作台，不能把响应里的 workspace 当成当前指针。同键异参409 `idempotency_conflict`；原创建对象后来被丢弃时，同参重放404，键仍保留，不重新创建或复活对象。

恢复目标必须属于本项目、未丢弃且已归档。此生命周期命令原子归档被替换的当前版、解除目标归档并切换项目指针；保留目标的全部业务 ID、内容、实体编辑版本、制作输入与媒体历史，不复制媒体或回退令牌。恢复当前版409 `workspace_already_current`。恢复不接受丢弃选项。

归档列表返回 `{items,total,offset,limit}`，排除当前与丢弃记录，按创建序号 `sequence DESC,id DESC` 排列；恢复不改变序号，再次归档仍是原记录。archived_at 显示最近一次归档时间。每项额外含 `episode_count/subject_count/asset_count/shot_count`：只计未删除分集、未归档主体、未删除资产及有效分集内未删除镜头。只对当前页工作台 ID 批量聚合。

所有新建、丢弃和恢复在项目短事务锁内完成；失败回滚旧状态、新对象和指针。sequence 包含已丢弃记录，永不复用。是否当前只由项目 active_workspace_id 决定，非当前版恰为归档或丢弃。没有单项工作台 GET、手工删除归档或解除丢弃接口。

归档内容可读，内容写入409 `workspace_archived`；丢弃工作台、子实体、业务历史和恢复入口404。嵌套归属错误、无权限或已删除项目404。版本冲突分别为409 `project_version_conflict`、`workspace_version_conflict`（当前指针）和 `entity_version_conflict`（设置）。冲突后须重新核对，不自动切换。
