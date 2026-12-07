from short_drama.agent.tools.contracts import ToolDescription

DESCRIPTION = ToolDescription(
    purpose="同步委派一个可独立完成的子任务，由主助手按真实回执整合交付。",
    usage=(
        "仅一层委派，subagent_type 固定 workbench-task，同轮最多 3 个并发，共享预算与额度。"
        "description 写清目标、验收标准且不弱化用户原要求；交接既有对象/资源/生成时仅在末尾"
        "附一个 workbench-inputs JSON 块（subjects/resources/generation_ids 各限 16 项）。"
        "短剧新增分集/主体/素材由主助手完成，子任务新增分镜须交接所属分集；子任务无 task、"
        "会话历史与全局记忆工具。"
    ),
    recovery=(
        "返回摘要、business_receipts 与 result_refs；仅以真实回执为准，不可凭摘要声称已保存，"
        "按 operation_id 回读核验后再整合交付。"
    ),
    example=(
        '{"subagent_type":"workbench-task",'
        '"description":"检查已交接分镜的连续性；返回问题清单和引用来源，不修改作品。"}'
    ),
).render()
