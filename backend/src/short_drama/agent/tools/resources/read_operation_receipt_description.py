from short_drama.agent.tools.contracts import ToolDescription

DESCRIPTION = ToolDescription(
    purpose="核对操作回执、分页回读被卸载的工具结果，或回读写入操作保存的原生实体。",
    usage=(
        "用于按 tool_result_offloaded 的 read_with 续读正文、核对委派交接的 business_receipts、"
        "或用 view=saved_entities 回读写入后的原生实体；不推测 ID，不重试写入。"
    ),
    recovery=(
        "只读并受当前 scope 与来源撤回限制；view=saved_entities 返回最新实体及 source_changed，"
        "未找到回执则回退核对原始回执清单。"
    ),
    example=(
        '{"operation_id":"375104027219726600","view":"result_page",'
        '"character_offset":0,"character_limit":4000}'
    ),
).render()
