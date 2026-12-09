import { errorMessage } from '@host/api/http';
import { skillsApi } from '@host/api/skills/catalog';
import type { AgentSkill, AgentSkillFilters } from '@host/types/assistant/engine';
import { useEffect, useState } from 'react';

const emptySkills: AgentSkill[] = [];

export function useSkillCandidates(query: string, mode: AgentSkillFilters['mode'], enabled: boolean, offset = 0, revision = 0) {
  const [result, setResult] = useState<{ search: string; items: AgentSkill[]; total: number; error: string; offset: number; revision: number }>();
  const search = JSON.stringify([query, mode]);
  useEffect(() => {
    if (!enabled) return;
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      void skillsApi.skills(offset, controller.signal, {
        query: query.trim() || undefined, mode, enabled: true, compatible_only: true,
      }).then((page) => {
        if (!controller.signal.aborted) setResult((old) => ({ search, offset, revision, total: page.total, error: '',
          items: offset && old?.search === search
            ? [...old.items.filter((item) => !page.items.some((next) => next.id === item.id)), ...page.items]
            : page.items,
        }));
      }, (error) => {
        if (!controller.signal.aborted) setResult((old) => ({ search, offset, revision, total: 0, error: errorMessage(error),
          items: old?.search === search ? old.items : [],
        }));
      });
    }, 150);
    return () => { window.clearTimeout(timer); controller.abort(); };
  }, [enabled, mode, offset, query, revision, search]);
  const current = enabled && result?.search === search ? result : undefined;
  return { items: current?.items ?? emptySkills, total: current?.total ?? 0,
    loading: enabled && (current?.offset !== offset || current.revision !== revision),
    error: current?.error ?? '',
  };
}

export function skillGroups(items: AgentSkill[]) {
  return [
    { name: '内置技能', items: items.filter((item) => item.builtin) },
    { name: '我的技能', items: items.filter((item) => !item.builtin) },
  ].filter((group) => group.items.length);
}
