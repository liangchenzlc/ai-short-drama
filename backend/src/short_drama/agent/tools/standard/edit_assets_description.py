from short_drama.agent.tools.contracts import ToolDescription

DESCRIPTION = ToolDescription(
    purpose="管理短剧工作台的主体与素材，或清除素材当前主图。",
    usage=(
        "先核对同工作台真实目录：同一角色不同服装/形态共用 subject_id，"
        "各自建独立素材；同一场景跨镜头复用。仅提取候选供勾选时用 propose_subjects；"
        "重做优先更新原 ID 而非先删后建。"
    ),
    recovery=(
        "同事务提交；clear_current_image 仅解除当前采用，保留图片组历史。"
        "版本冲突先重读目录，范围拒绝停止重试并说明未写入项。"
    ),
    example=(
        '{"project_id":"101","workspace_id":"201","actions":[{"action":"create_subject",'
        '"key":"hero","values":{"kind":"character","name":"林夏","summary":"冷静侦探"}},'
        '{"action":"create_asset","key":"hero_coat","values":{"kind":"character",'
        '"name":"雨衣造型","subject_id":"$hero"}}]}'
    ),
).render()
