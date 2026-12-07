from short_drama.agent.tools.contracts import ToolDescription

DESCRIPTION = ToolDescription(
    purpose="把已授权的会话 ResourceRef 显式复制到当前沙箱工作区相对路径。",
    usage=(
        "代码或子任务需在工作区打开已交接文件时调用；仅接受本 scope 获准的 ResourceRef "
        "与不含 .. 的相对路径，不接受宿主机路径或 URL。"
    ),
    recovery="复制到当前工作区且不改原资源；校验失败时回到来源目录核对真实 ResourceRef。",
    example=(
        '{"resources":[{"resource":{"schema_version":1,"kind":"text","ref_id":"sandbox:abc",'
        '"uri":"artifact://123","source":"sandbox_artifact","version":null,'
        '"checksum":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",'
        '"metadata":{},"availability":"available"},"path":"inputs/notes.md"}]}'
    ),
).render()
