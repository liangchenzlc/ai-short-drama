from short_drama.agent.tools.contracts import ToolDescription

DESCRIPTION = ToolDescription(
    purpose="按行分段读取当前沙箱工作区中的 UTF-8 文本或代码文件。",
    usage="已确认工作区路径后读取；不读宿主机路径，勿把输出状态头复制进编辑内容。",
    recovery="只读返回正文与分页提示，二进制文件会被拒；长文件按 offset/limit 续读。",
    example='{"file_path":"/workspace/notes.md","offset":0,"limit":100}',
).render()
