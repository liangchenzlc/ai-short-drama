from short_drama.agent.tools.contracts import ToolDescription

DESCRIPTION = ToolDescription(
    purpose="以有界增量创建、修改、移动、删除无限画布节点或更新连线。",
    usage=(
        "先读取画布与节点最新修订；修改已有节点须同时带公共 row_version 与本人 "
        "private_revision。不提交整份替换文档、不猜媒体 URL，不写标准项目分镜。"
    ),
    recovery=(
        "按 actions 顺序原子生效并返回新修订与 result_refs；版本冲突先重读受影响节点。"
        "生成媒体请调用独立媒体工具。"
    ),
    example=(
        '{"project_id":"375104027219726336","canvas_id":"main","patch":'
        '{"expected_revision":"4","actions":[{"action":"create_node","key":"note",'
        '"values":{"type":"text","title":"备注","content":"画面提示"}}]}}'
    ),
).render()
