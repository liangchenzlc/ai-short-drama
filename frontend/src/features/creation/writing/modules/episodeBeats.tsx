import { beatKinds } from '@host/features/creation/writing/brief/briefOptions';
import { newId } from '@host/features/creation/writing/brief/briefStore';
import { Icon } from '@host/shared/ui/Icon';
import type { BeatDraft } from '@host/types/creation/writing/brief/ProjectBrief';

const intensityLevels = [1, 2, 3, 4, 5];

/** 一集的节拍：3–5 条，就是这一集的节奏。 */
export function EpisodeBeats({
  beats,
  readOnly,
  onChange,
}: {
  beats: BeatDraft[];
  readOnly: boolean;
  onChange: (beats: BeatDraft[]) => void;
}) {
  function edit(id: string, patch: Partial<BeatDraft>) {
    onChange(beats.map((beat) => (beat.id === id ? { ...beat, ...patch } : beat)));
  }

  function add() {
    onChange([...beats, { id: newId(), name: '', kind: 'conflict', intensity: 3 }]);
  }

  function remove(id: string) {
    onChange(beats.filter((beat) => beat.id !== id));
  }

  const addButton = !readOnly && (
    <button type="button" className="wbAdd" onClick={add}>
      <Icon name="plus" size={14} />
      节拍
    </button>
  );

  if (beats.length === 0) {
    return (
      <div className="wbBeatList">
        <p className="wbEmptyNote">这一集还没有节拍</p>
        {addButton}
      </div>
    );
  }

  return (
    <div className="wbBeatList">
      <ol className="wbBeats">
        {beats.map((beat, index) => (
          <li key={beat.id} className="wbBeat">
            <span className="wbBeatNo">{String(index + 1).padStart(2, '0')}</span>
            <input
              className="wbBeatName"
              aria-label={`第 ${index + 1} 个节拍`}
              readOnly={readOnly}
              placeholder="这一下发生什么"
              value={beat.name}
              onChange={(event) => edit(beat.id, { name: event.target.value })}
            />
            <select
              className="wbBeatKind"
              aria-label={`第 ${index + 1} 个节拍的类型`}
              disabled={readOnly}
              value={beat.kind}
              onChange={(event) => edit(beat.id, { kind: event.target.value as BeatDraft['kind'] })}
            >
              {beatKinds.map((kind) => (
                <option key={kind.id} value={kind.id}>
                  {kind.label}
                </option>
              ))}
            </select>
            <span className="wbBeatLevels" role="group" aria-label="情绪强度">
              {intensityLevels.map((level) => (
                <button
                  key={level}
                  type="button"
                  className={`wbBeatLevel${level <= beat.intensity ? ' isOn' : ''}`}
                  aria-label={`强度 ${level}`}
                  aria-pressed={level === beat.intensity}
                  disabled={readOnly}
                  onClick={() => edit(beat.id, { intensity: level })}
                />
              ))}
            </span>
            {!readOnly && (
              <button
                type="button"
                className="wbRemove"
                aria-label={`删除${beat.name || '节拍'}`}
                onClick={() => remove(beat.id)}
              >
                <Icon name="close" size={14} />
              </button>
            )}
          </li>
        ))}
      </ol>
      {addButton}
    </div>
  );
}
