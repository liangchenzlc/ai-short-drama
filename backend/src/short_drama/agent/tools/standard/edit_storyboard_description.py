from short_drama.agent.tools.contracts import ToolDescription

DESCRIPTION = ToolDescription(
    purpose="管理指定分集的分镜列表、镜头素材关联或清除镜头当前主图。",
    usage=(
        "每批最多新建 3 镜，同集结构批次串行并沿用回执的新 shots_version。"
        "拆镜填 source_excerpt 前须先读当前版本的本集剧本；不要把生图提示词写进 script。"
        "用户仅需待审拍摄计划时改用 propose_director_plan。"
    ),
    recovery=(
        "同事务提交并返回最新 shots_version 与 result_refs。"
        "遇版本冲突或未读剧本报错时，先重读该集剧本与分镜再续接。"
    ),
    example=(
        '{"project_id":"101","workspace_id":"201","episode_id":"301","shots_version":"1",'
        '"actions":[{"action":"create_shot","key":"s1","values":'
        '{"script":"她走进旧站","duration_ms":3000}}]}'
    ),
).render()
