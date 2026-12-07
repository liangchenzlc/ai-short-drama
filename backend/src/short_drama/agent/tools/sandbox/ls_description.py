from short_drama.agent.tools.contracts import ToolDescription

DESCRIPTION = ToolDescription(
    purpose="列出当前隔离沙箱工作区指定目录中的文件和子目录。",
    usage="读写或编辑工作区文件前先确认路径；仅接受工作区绝对路径，不扫描宿主机。",
    recovery="只读返回条目名与类型；路径不存在时回到 /workspace 重新列出。",
    example='{"path":"/workspace"}',
).render()
