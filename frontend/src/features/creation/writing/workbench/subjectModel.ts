import type { SubjectKind } from '@host/types/creation/subjects/subjects';

type SubjectField = { key: string; label: string; placeholder?: string; options?: string[] };

export const subjectKinds: SubjectKind[] = ['character', 'scene', 'prop'];
export const subjectSchema: Record<SubjectKind, { label: string; nameLabel: string; fields: SubjectField[]; summary: string; description: string }> = {
  character: {
    label: '角色', nameLabel: '姓名 / 称号',
    fields: [
      { key: 'gender', label: '性别', options: ['未知', '女', '男', '其他'] },
      { key: 'age', label: '年龄', placeholder: '如 28、30 岁左右' },
      { key: 'identity', label: '职业/身份', placeholder: '如记者、斗战胜佛' },
      { key: 'role', label: '角色类型', options: ['主角', '配角', '反派', '群像角色', '其他'] },
    ],
    summary: '用一句话概括角色的身份与核心动机',
    description: '视觉形象、核心标签、身份背景、成长经历、性格特点、角色关系与成长弧线',
  },
  scene: {
    label: '场景', nameLabel: '场景名称',
    fields: [
      { key: 'location', label: '内外景', options: ['内景', '外景', '内外景'] },
      { key: 'time', label: '时间', options: ['清晨', '白天', '黄昏', '夜晚', '不限'] },
      { key: 'place', label: '地点/空间', placeholder: '如老城区、车站候车厅' },
      { key: 'role', label: '场景类型', options: ['主要场景', '次要场景', '过渡场景', '其他'] },
    ],
    summary: '用一句话概括这个场景与故事的联系',
    description: '空间布局、视觉氛围、光影色彩、关键陈设、地点背景与剧情作用',
  },
  prop: {
    label: '道具', nameLabel: '道具名称',
    fields: [
      { key: 'role', label: '道具类型', options: ['关键道具', '线索道具', '随身物品', '武器', '服饰', '其他'] },
      { key: 'owner', label: '所属角色', placeholder: '如林晚、多人共用' },
      { key: 'material', label: '材质', placeholder: '如纸张、黄铜、木质' },
      { key: 'size', label: '尺寸/规格', placeholder: '如掌心大小、长约 20 厘米' },
    ],
    summary: '用一句话概括道具的特征与剧情用途',
    description: '外观特征、材质细节、来历背景、使用方式、剧情作用与状态变化',
  },
};

export const normalizeSubjectName = (name: string) => name.normalize('NFKC').replace(/\s/g, '').toLocaleLowerCase();

export function subjectFieldValue(key: string, value = '') {
  return key === 'age' && /^\d+$/.test(value) ? `${value} 岁` : value;
}
