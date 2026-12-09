import { frameAncestors, FRAME_HEADER_HEIGHT, FRAME_PADDING } from './canvas-frame';
import type { CanvasConnection, CanvasNodeData } from '@/types/canvas';

function groupGeometry(children: CanvasNodeData[]) {
    const x = Math.min(...children.map(n => n.position.x)) - FRAME_PADDING;
    const y = Math.min(...children.map(n => n.position.y)) - FRAME_PADDING - FRAME_HEADER_HEIGHT;
    const width = Math.max(...children.map(n => n.position.x + n.width)) + FRAME_PADDING - x;
    const height = Math.max(...children.map(n => n.position.y + n.height)) + FRAME_PADDING - y;
    return {position:{x,y}, width, height};
}

export function fitParentGroups(nodes: CanvasNodeData[], changed: Set<string>) {
    if (!nodes.some(n => changed.has(n.id) && n.parentId)) return nodes;
    const byId = new Map(nodes.map(n => [n.id, n]));
    const affected = new Set(nodes.filter(n => changed.has(n.id)).flatMap(n => frameAncestors(n, byId)));
    const groups = nodes.filter(n => n.metadata?.group && affected.has(n.id)).sort((a,b) => frameAncestors(b,byId).length - frameAncestors(a,byId).length);
    if (!groups.length) return nodes;
    for (const group of groups) {
        const children = nodes.filter(n => n.parentId === group.id).map(n => byId.get(n.id)!);
        if (!children.length || group.metadata?.frame?.collapsed) continue;
        const geometry = groupGeometry(children);
        byId.set(group.id, {...group, ...geometry, metadata:{...group.metadata,frame:{collapsed:false,expandedWidth:geometry.width,expandedHeight:geometry.height}}});
    }
    return nodes.map(n => byId.get(n.id)!);
}

export function groupSelection(nodes: CanvasNodeData[], selected: Set<string>, group: CanvasNodeData) {
    const parents = new Map(nodes.map(node => [node.id, node]));
    const ancestors = (node: CanvasNodeData) => frameAncestors(node, parents);
    const roots = nodes.filter(node => selected.has(node.id) && !ancestors(node).some(id => selected.has(id)));
    if (roots.length < 2) throw new Error('请选择至少两个独立节点');
    const rootsById = new Set(roots.map(node => node.id));
    const parent = ancestors(roots[0]).find(id => parents.get(id)?.metadata?.group && roots.every(node => ancestors(node).includes(id)));
    const outer = parent ? 1 + ancestors(parents.get(parent)!).filter(id => parents.get(id)?.metadata?.group).length : 0;
    for (const node of nodes.filter(node => node.metadata?.group)) {
        const lineage = [node.id, ...ancestors(node)];
        const i = lineage.findIndex(id => rootsById.has(id));
        if (i >= 0 && outer + 1 + lineage.slice(0, i + 1).filter(id => parents.get(id)?.metadata?.group).length > 3) throw new Error('组最多可嵌套 3 层');
    }
    if (outer >= 3) throw new Error('组最多可嵌套 3 层');
    const geometry = groupGeometry(roots);
    const container: CanvasNodeData = { ...group, ...geometry, parentId: parent, title: '组', metadata: { group: true, frame: { collapsed: false, expandedWidth: geometry.width, expandedHeight: geometry.height } } };
    return fitParentGroups([container, ...nodes.map(node => rootsById.has(node.id) ? { ...node, parentId: group.id } : node)], new Set([group.id]));
}

export function dissolveGroup(nodes: CanvasNodeData[], id: string) {
    return nodes.filter(node => node.id !== id).map(node => node.parentId === id ? { ...node, parentId: undefined } : node);
}

export function copiedEdges(edges: CanvasConnection[], ids: Map<string, string>, newId: () => string) {
    return edges.flatMap(edge => {
        const fromNodeId = ids.get(edge.fromNodeId), toNodeId = ids.get(edge.toNodeId);
        return fromNodeId && toNodeId ? [{ ...edge, id: newId(), fromNodeId, toNodeId }] : [];
    });
}

export function planGroupRun(ids: string[], edges: CanvasConnection[]) {
    const inputs = new Map(ids.map(id => [id, new Set<string>()]));
    const outputs = new Map(ids.map(id => [id, new Set<string>()]));
    for (const { fromNodeId: from, toNodeId: to } of edges) if (inputs.has(from) && inputs.has(to)) {
        inputs.get(to)!.add(from); outputs.get(from)!.add(to);
    }
    const degree = new Map(ids.map(id => [id, inputs.get(id)!.size]));
    const order = ids.filter(id => !degree.get(id));
    for (const id of order) for (const to of outputs.get(id)!) {
        const count = degree.get(to)! - 1; degree.set(to, count); if (!count) order.push(to);
    }
    const remainder = ids.find(id => degree.get(id));
    const path = new Map<string, number>();
    let cursor = remainder;
    while (cursor && !path.has(cursor)) {
        path.set(cursor, path.size); cursor = [...inputs.get(cursor)!].find(id => degree.get(id));
    }
    return { order, inputs, cycle: cursor ? [...path.keys()].slice(path.get(cursor)) : [] };
}

export async function runGroup(plan: ReturnType<typeof planGroupRun>, execute: (id: string) => Promise<boolean>, signal: AbortSignal, update: (id: string, result: '成功' | '失败' | '已跳过') => void) {
    if (plan.cycle.length) throw new Error('组内存在循环依赖');
    const blocked = new Set<string>();
    for (const id of plan.order) {
        let result: '成功' | '失败' | '已跳过' = '已跳过';
        if (!signal.aborted && ![...plan.inputs.get(id)!].some(input => blocked.has(input))) {
            try { result = await execute(id) ? '成功' : '失败'; } catch { result = '失败'; }
        }
        if (signal.aborted && result !== '成功') result = '已跳过';
        if (result !== '成功') blocked.add(id);
        update(id, result);
    }
}
