from short_drama.agent.tools.contracts import ToolDescription

DESCRIPTION = ToolDescription(
    purpose="在当前沙箱工作区新建文件或整份覆写指定文件。",
    usage="仅用于新建或明确要求整份重写；小范围修改已有文件请先读后用 edit_file。",
    recovery="仅写当前 scope 工作区，不自动入库；失败先核对目标文件状态，不随意换路径。",
    example='{"file_path":"/workspace/outline.md","content":"完整文本"}',
).render()
