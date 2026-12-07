from short_drama.agent.tools.contracts import ToolDescription

DESCRIPTION = ToolDescription(
    purpose="按准确名称和冻结版本激活所需创作方法（Skill）正文。",
    usage=(
        "检索确认适用或执行用户手选方法前调用；勿猜测名称版本或重复激活。"
        "方法内引用的兄弟方法须先检索核对，加载方法不等于已读其附件且不扩大工具授权。"
    ),
    recovery="返回 activation_id 与冻结 manifest；预算不足时先释放已完成阶段的自动方法。",
    example=(
        '{"name":"drama-storyboard-planning","content_version":"2",'
        '"purpose":"把已选剧情拆成连贯分场"}'
    ),
).render()
