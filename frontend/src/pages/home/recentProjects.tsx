import { projectsApi } from '@host/api/projects/management';
import { ProjectCard } from '@host/features/projects/list/ProjectCard';
import { Button, Skeleton } from 'antd';
import { useHomeList } from './useHomeList';
import '../../features/projects/list/index.css';

const recentProjects = async (signal: AbortSignal) => (await projectsApi.list(0, '', signal, 4)).items;

export function RecentProjects() {
  const list = useHomeList(recentProjects);
  if (list.status === 'ready' && !list.items.length) return null;
  return (
    <section className="homeProjects" aria-labelledby="homeProjectsTitle">
      <h2 id="homeProjectsTitle">最近项目</h2>
      {list.status === 'error' && (
        <div className="homeListIssue">
          <span role="alert">最近项目加载失败。</span>
          <Button type="text" size="small" onClick={list.retry}>重试</Button>
        </div>
      )}
      {list.status !== 'ready' && (
        <div className="homeProjectGrid" style={{ visibility: list.status === 'error' ? 'hidden' : undefined }} role="status" aria-label="正在加载最近项目">
          {[0, 1, 2, 3].map((item) => <Skeleton.Image key={item} className="homeProjectSkeleton" />)}
        </div>
      )}
      {list.status === 'ready' && (
        <div className="homeProjectGrid">
          {list.items.map((project) => <ProjectCard key={project.projectId} project={project} />)}
        </div>
      )}
    </section>
  );
}
