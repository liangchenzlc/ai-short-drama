from dataclasses import replace

from short_drama.agent.tools.contracts import ToolDescription

_PLAN = ToolDescription(
    purpose="记录并更新当前任务的简短执行计划。",
    when_to_use="复杂任务开始前记录步骤，执行中及时更新进展和结果。",
    avoid=(
        "普通讨论不建计划；不要同时保留多个执行中步骤或重复提交未变的计划。"
        "聊天交付时先完成最后一次计划更新，再发唯一一份正文，不把正文和本工具混在同轮。"
    ),
    prerequisites="仅主助手可用；提供完整的 1–20 个步骤，每个标题为 1–160 字。",
    effect="整体替换任务计划；内容变化时保存新版本并实时通知界面，不修改作品。",
    returns="返回 updated、当前 plan_revision 和完整 steps；相同内容不增加版本。",
    recovery="参数不合法时修正完整列表后重试；恢复任务时依据当前计划和真实成果继续。",
    example='{"steps":[{"title":"读取素材","status":"in_progress"},{"title":"核对结果","status":"pending"}]}',
)
DESCRIPTION = _PLAN.render()
STANDARD_DESCRIPTION = replace(
    _PLAN,
    when_to_use=(
        "标准工作台写剧本、素材、分镜或提示词前，按用户要求一次登记 delivery。纯讨论不登记。"
        "仅写剧本用 episode_script；拆镜用 shots，分别声明脚本、原文引用（from_episode_script）、"
        "图片提示词、视频提示词中用户要求的交付项；替换前先锁定范围。"
    ),
    prerequisites=(
        "仅主助手可用。present 可复用现稿，written 必须有本轮回执。"
        "明确的素材引用按镜填 assets_by_position；只填用户指定的镜数和总时长。"
        "手选或明确指定的 Skill 必须在相关写入前加载，且实际送入该步请求。"
        "用户点名的必用 Skill 写入 required_skills，查不到也不跳过。"
    ),
    effect=(
        "同一轮用户输入锁定 delivery；后续更新省略它。服务端追加并结算「核对原生交付」；"
        "不要在 steps 中创建、回传或改动这一项。完成工具工作后直接给出最终回复。"
        "只有用户明确要求改写非空提示词，才登记该对象及用途的 replace_prompts。"
    ),
    example=(
        '{"steps":[{"title":"从剧本拆镜","status":"in_progress"}],"delivery":'
        '{"shots":{"count":3,"duration_ms":9000,"script":"written",'
        '"from_episode_script":true,"image_prompt":"present"}}}'
    ),
).render()
