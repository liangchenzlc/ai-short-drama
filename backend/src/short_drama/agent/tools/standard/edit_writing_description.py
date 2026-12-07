from short_drama.agent.tools.contracts import ToolDescription

DESCRIPTION = ToolDescription(
    purpose="保存短剧工作台的设置、故事梗概、全局大纲以及分集大纲/正文。",
    usage=(
        "先读取最新内容与版本再修改。局部改词改句优先用 edit_episode_text（提供唯一 "
        "old_text 或前端选区 span），勿整集覆盖；写入故事文档或长分集时单次只提交 1 个动作"
        "且勿与其它工具并行调用，长字段建议分批每次只写 1~2 个字段，正常修改请省略 allow_clear。"
        "若任务已锁定单个 episode_id，不可增删或重排分集；方法产出的文本文件先提取字段再保存。"
    ),
    recovery=(
        "同事务提交，修改非空剧本自动归档历史并支持撤销。版本冲突、old_text 未匹配或"
        "多处匹配时先重读最新正文再试；范围拒绝则停止重试并说明。"
    ),
    example=(
        '{"project_id":"101","workspace_id":"201","actions":[{"action":"edit_episode_text",'
        '"episode_id":"301","row_version":"2","field":"script",'
        '"old_text":"她推开门。","new_text":"她深吸一口气，猛地推开铁门。"}]}'
    ),
).render()
