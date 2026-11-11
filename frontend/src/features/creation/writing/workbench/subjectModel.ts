import type { DemoSubject, DemoSubjectKind } from '@host/types/creation/writing/writingDemo';

type SubjectField = { key: string; label: string; placeholder?: string; options?: string[] };

export const subjectKinds: DemoSubjectKind[] = ['character', 'scene', 'prop'];
export const subjectSchema: Record<DemoSubjectKind, { label: string; nameLabel: string; fields: SubjectField[]; summary: string; description: string }> = {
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

export function describeSubject(subject: DemoSubject) {
  const { name, kind, fields: values } = subject;
  if (kind === 'character') return [
    `${name}\n角色类型：${values.role || '未定'}`,
    `视觉形象：${values.gender || '性别未定'}${values.age ? `，${subjectFieldValue('age', values.age)}` : ''}，衣着简洁，眼神里带着不肯退让的执着。人物的外在状态随故事进展逐渐变化。`,
    `核心标签：追寻真相、克制执着、在选择中成长`,
    `身份背景：${values.identity || '与故事核心事件有着密切联系的人'}。${values.summary || `${name}原本习以为常的生活，被一件意外打破；寻找答案，也意味着重新面对自己。`}`,
    `成长经历：过去的一次失去让${name}学会隐藏情绪。新的线索将旧事重新带回眼前，也让曾经回避的问题变得无法逃避。`,
    `性格特点：谨慎、敏锐、重视承诺。表面保持冷静，触及在意的人与事时会不顾后果。`,
    `角色关系：与同行者从试探走向信任；与掌握秘密的人既相互依赖，也存在无法回避的立场冲突。`,
    `成长弧线：独自追问答案 → 学会信任并承担选择的代价 → 接受真实的过去，主动决定自己的未来。`,
  ].join('\n\n');
  if (kind === 'scene') return [
    `${name}\n场景类型：${values.role || '未定'}`,
    `空间布局：${values.place || name}。主要活动区域与一条隐蔽通道相连，出入口、遮挡和人物动线清晰，适合对话、寻找线索与冲突发生。`,
    `视觉氛围：${values.summary || '熟悉的空间里藏着被时间掩盖的细节，安静的表象下始终有一丝不安。'}`,
    `光影色彩：${values.time || '不同时段'}的自然光与局部灯光形成层次。低饱和的环境色衬托关键物件，光线随情绪与剧情转折发生变化。`,
    `关键陈设：保留使用痕迹的桌椅、墙面上的旧记录，以及一处容易被忽略却关系到真相的细节。`,
    `地点背景：这里曾见证故事中的重要往事，空间的陈旧与改动暗示着人物试图隐藏的过去。`,
    `剧情作用：承接人物相遇与线索揭示；在故事后段重返此地时，同样的空间呈现出截然不同的意义。`,
  ].join('\n\n');
  return [
    `${name}\n道具类型：${values.role || '未定'}`,
    `外观特征：${values.size || '便于随身携带'}，轮廓明确，表面留有长期使用的痕迹，一处不起眼的标记是辨认它的关键。`,
    `材质细节：以${values.material || '与故事年代相符的材质'}制作，边缘、触感与磨损程度保持一致，近景中可辨认细小纹理。`,
    `来历背景：${values.owner ? `与${values.owner}有关` : '从过去的一段重要经历中流转至今'}，它的真正来历会随调查逐步揭晓。`,
    `使用方式：由人物在关键时刻拿出、传递或藏匿；每一次出现都与新的信息或关系变化有关。`,
    `剧情作用：${values.summary || '连接不同人物与事件的线索，看似平常，却能改变人物对真相的判断。'}`,
    `状态变化：初次出现时细节被遮蔽 → 调查中被重新辨认 → 最终揭示其完整意义，成为人物作出选择的依据。`,
  ].join('\n\n');
}

export function createGeneratedSubjects(): DemoSubject[] {
  const examples: { kind: DemoSubjectKind; name: string; fields: Record<string, string> }[] = [
    { kind: 'character', name: '林晚', fields: { gender: '女', age: '28', identity: '调查记者', role: '主角', summary: '一封迟到多年的信，让她重新追寻一段被遗忘的真相。' } },
    { kind: 'character', name: '陈默', fields: { gender: '男', age: '32', identity: '前车站值班员', role: '配角', summary: '守着旧车站的最后一个夜晚，也守着一段不敢说出的往事。' } },
    { kind: 'character', name: '周叔', fields: { gender: '男', age: '60 岁左右', identity: '退休站长', role: '配角', summary: '他记得每一班列车，却对那一夜发生的事始终保持沉默。' } },
    { kind: 'scene', name: '旧车站', fields: { location: '内景', time: '夜晚', place: '老城区 · 候车厅', role: '主要场景', summary: '一座即将关闭的车站，保存着所有人都想遗忘的旧事。' } },
    { kind: 'scene', name: '雨夜站台', fields: { location: '外景', time: '夜晚', place: '旧车站 · 末端站台', role: '主要场景', summary: '最后一班列车离开后，一个熟悉的身影出现在雨幕里。' } },
    { kind: 'scene', name: '档案室', fields: { location: '内景', time: '白天', place: '车站二楼', role: '次要场景', summary: '层层积灰的旧档案里，少了一页最关键的记录。' } },
    { kind: 'prop', name: '旧信', fields: { role: '线索道具', owner: '林晚', material: '泛黄信纸', size: '普通信封大小', summary: '没有寄件人的旧信，邮戳上的日期却来自明天。' } },
    { kind: 'prop', name: '黄铜怀表', fields: { role: '关键道具', owner: '陈默', material: '黄铜、玻璃', size: '掌心大小', summary: '停在凌晨两点的怀表，背面刻着一个被遗忘的名字。' } },
    { kind: 'prop', name: '半张车票', fields: { role: '线索道具', owner: '周叔', material: '硬质纸票', size: '约 3 × 5 厘米', summary: '一张被撕去目的地的车票，连起了三个人的过去。' } },
  ];
  return examples.map((example) => {
    const subject = { ...example, id: crypto.randomUUID(), archived: false };
    return { ...subject, fields: { ...subject.fields, description: describeSubject(subject) } };
  });
}
