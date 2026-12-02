import { projectError, projectsApi } from '@host/api/projects/management';
import { Alert, Button, Spin } from 'antd';
import { useEffect, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
export function CanvasLaunch({ projectId, canvasId }: { projectId: string; canvasId: string | null }) {
  const [error, setError] = useState('');
  const [revision, setRevision] = useState(0);
  const [params] = useSearchParams();
  const assistant = params.get('assistant');
  const conversation = params.get('conversation');
  useEffect(() => {
    const controller = new AbortController();
    setError('');
    if (!canvasId) {
      setError('项目暂时没有可打开的主画布，请返回项目列表重新载入。');
      return;
    }
    void projectsApi
      .canvas(projectId, canvasId, controller.signal)
      .then((canvas) => {
        if (controller.signal.aborted) return;
        const query = new URLSearchParams();
        if (assistant === '1') query.set('assistant', '1');
        if (conversation) query.set('conversation', conversation);
        window.location.replace(`/canvas-app/canvas/${encodeURIComponent(canvas.source_key)}${query.size ? `?${query}` : ''}`);
      })
      .catch((cause) => {
        if (!controller.signal.aborted) setError(projectError(cause));
      });
    return () => controller.abort();
  }, [projectId, canvasId, revision, assistant, conversation]);
  return error ? (
    <Alert
      type="error"
      showIcon
      message={error}
      action={<Button onClick={() => setRevision((value) => value + 1)}>重试</Button>}
    />
  ) : (
    <div className="studio-empty" role="status">
      <Spin /> 正在打开画布…
    </div>
  );
}
