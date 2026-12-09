import { useEffect, useRef, useState } from 'react';
import { App } from 'antd';
import { getFrameChildIds } from '@/lib/canvas/canvas-frame';
import { planGroupRun, runGroup } from '@/lib/canvas/canvasGroup';
import { getNodeGenerationMode } from '@/lib/canvas/node-registry';
import type { CanvasConnection, CanvasGenerationMode, CanvasNodeData } from '@/types/canvas';
import type { CanvasNodeGenerationOptions } from './use-canvas-generation-executor';

type Generate = (id: string, mode: CanvasGenerationMode, prompt: string, options: CanvasNodeGenerationOptions) => Promise<void>;
export function useGroupRun(scope: string, nodes: {current: CanvasNodeData[]}, edges: {current: CanvasConnection[]}, generate: Generate, script: (id: string, prompt: string, signal: AbortSignal) => Promise<boolean | undefined>) {
    const { message } = App.useApp();
    const notice = (type: 'info' | 'warning', content: string) => message.open({type, content, className:'workspaceActionNotice'});
    const active = useRef<AbortController | null>(null);
    const [progress, setProgress] = useState<{id: string; value: string} | null>(null);
    const [warnings, setWarnings] = useState<Map<string, string>>(new Map());
    useEffect(() => {
        setProgress(null); setWarnings(new Map());
        return () => { active.current?.abort(); active.current = null; };
    }, [scope]);
    async function toggle(id: string) {
        if (active.current) {
            if (progress?.id === id) active.current.abort(); else notice('info', '请先停止正在执行的组');
            return;
        }
        const children = getFrameChildIds(id, nodes.current);
        const ids = nodes.current.filter(node => children.has(node.id) && getNodeGenerationMode(node)).map(n => n.id);
        const plan = planGroupRun(ids, edges.current);
        if (plan.cycle.length) { setWarnings(new Map(plan.cycle.map(key => [key, '循环依赖']))); notice('warning', '组内存在循环依赖，未执行任何节点'); return; }
        if (!ids.length) { notice('info', '组内没有可生成节点'); return; }
        const controller = new AbortController(); active.current = controller;
        const counts = { '成功': 0, '失败': 0, '已跳过': 0 };
        let done = 0; setWarnings(new Map()); setProgress({id, value: '0/' + ids.length});
        try {
            await runGroup(plan, async key => {
                const node = nodes.current.find(n => n.id === key), mode = node && getNodeGenerationMode(node);
                if (!node || !mode || !nodes.current.some(n => n.id === id)) return false;
                const prompt = node.metadata?.composerContent ?? node.metadata?.prompt ?? '';
                if (node.type === 'script') return !!await script(key, prompt, controller.signal);
                let completed = false;
                await generate(key, mode, prompt, {controller, groupMembers: children, onCompleted: () => { completed = true; }});
                return completed;
            }, controller.signal, (key, result) => {
                if (active.current !== controller) return;
                counts[result]++; setProgress({id, value: ++done + '/' + ids.length});
                if (result !== '成功') setWarnings(current => new Map(current).set(key, result));
            });
            if (active.current === controller) notice('info', '成功 ' + counts.成功 + '，失败 ' + counts.失败 + '，跳过 ' + counts.已跳过);
        } finally { if (active.current === controller) { active.current = null; setProgress(null); } }
    }
    return {progress, warnings, toggle};
}
