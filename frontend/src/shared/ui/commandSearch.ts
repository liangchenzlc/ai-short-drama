export type CommandGroup = '画布节点' | '画布动作' | '创建节点' | '资产' | '导航';
export type PaletteCommand = { group: CommandGroup; id: string; label: string; keywords?: string; shortcut?: string; disabled?: boolean; run: () => unknown };
const groups: CommandGroup[] = ['画布节点', '画布动作', '创建节点', '资产', '导航'];
export const navigationCommands = (navigate: (to: string) => unknown): PaletteCommand[] => [
  ['首页', '/'], ['项目', '/projects'], ['资产库', '/media-library/all'], ['配置', '/settings'], ['账号', '/account'],
].map(([label, id]) => ({group: '导航', label, id, run: () => navigate(id)}));
function score(text: string, query: string) {
  if (!query) return 1;
  const value = text.toLowerCase();
  if (value === query) return 1000;
  const start = value.indexOf(query);
  if (start >= 0) return 500 + 1 / (start + 1);
  let last = -1, first = -1;
  for (const letter of query) {
    last = value.indexOf(letter, last + 1); if (last < 0) return 0;
    if (first < 0) first = last;
  }
  return 1 + query.length / (last - first + 1);
}
export function searchCommands(items: PaletteCommand[], search: string, expanded: Set<CommandGroup>) {
  const query = search.trim().toLowerCase().replace(/\s+/g, '');
  const matches = items.map(item => ({item, rank: Math.max(score(item.label, query), score(item.keywords || '', query) * 0.8)})).filter(x => x.rank > 0).sort((a,b) => b.rank - a.rank);
  return groups.flatMap(group => {
    const commands = matches.filter(x => x.item.group === group).map(x => x.item);
    const visible = expanded.has(group) ? commands : commands.slice(0, 5);
    return visible.length ? [{group, visible, more: commands.length - visible.length}] : [];
  });
}
