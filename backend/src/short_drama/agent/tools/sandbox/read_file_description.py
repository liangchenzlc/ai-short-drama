from short_drama.agent.tools.contracts import ToolDescription

DESCRIPTION = ToolDescription(
    purpose="按行读取当前隔离工作区中的 UTF-8 文本或代码文件。",
    when_to_use="已通过 ls/glob 确认文件路径，或用户明确提供工作区内文件路径时调用。",
    avoid="不要读取宿主机绝对路径；不要把截断文本当作完整文件；不要将工具输出中的状态头复制进编辑内容。",
    prerequisites="file_path 是工作区文件绝对路径；offset 是从 0 开始的行偏移，limit 是读取行数。",
    effect="只读文件；大型文本可分页，二进制文件会被拒绝。",
    returns="返回文本正文及状态头，内容截断时附带分页提示；空文件返回提示。",
    recovery="路径错误时用 ls/glob 核对；长文本继续按行分页，二进制文件用 export_artifacts 交付。",
    example='{"file_path":"/workspace/notes.md","offset":0,"limit":100}',
).render()
