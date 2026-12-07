from short_drama.agent.tools.contracts import ToolDescription

DESCRIPTION = ToolDescription(
    purpose="记录并更新当前任务的步骤进度卡片。",
    usage=(
        "步骤较多（超过 4 步）或多阶段复杂任务开始前建立并实时更新；普通讨论或 1–3 步简单操作"
        "不建计划。最多一个步骤为 in_progress；最后一次更新完成后再发唯一一份正文。"
    ),
    recovery="整体替换步骤列表并同步界面，不修改作品；恢复任务时依据当前计划与真实成果继续。",
    example=(
        '{"steps":[{"title":"读取工作台剧本","status":"in_progress"},'
        '{"title":"修改第1集对白","status":"pending"}]}'
    ),
).render()
