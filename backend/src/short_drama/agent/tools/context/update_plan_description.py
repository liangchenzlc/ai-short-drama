from short_drama.agent.tools.contracts import ToolDescription

DESCRIPTION = ToolDescription(
    purpose="记录并更新当前任务的简短执行计划。",
    when_to_use="复杂任务开始前记录步骤，执行中及时更新进展和结果。",
    avoid="普通讨论不建计划；不要把计划当作成果，不要同时保留多个执行中步骤。",
    prerequisites="仅主助手可用；提供完整的 1–20 个步骤，每个标题为 1–160 字。",
    effect="整体替换任务计划；内容变化时保存新版本并实时通知界面，不修改作品。",
    returns="返回 updated、当前 plan_revision 和完整 steps；相同内容不增加版本。",
    recovery="参数不合法时修正完整列表后重试；恢复任务时依据当前计划和真实成果继续。",
    example='{"steps":[{"title":"读取素材","status":"in_progress"},{"title":"核对结果","status":"pending"}]}',
).render()
