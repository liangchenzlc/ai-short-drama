import { Button } from 'antd';
import { LoaderCircle } from 'lucide-react';
import type { ComponentPropsWithRef } from 'react';

/** Reserve the same icon slot before, during and after a request. */
export function BusyButton({ icon, loading, ...props }: ComponentPropsWithRef<typeof Button>) {
  const spinner = <span className="busyButtonIcon"><LoaderCircle className="studioSpinner" size={14} aria-hidden /></span>;
  return <Button {...props} icon={<span className="busyButtonIcon" aria-hidden>{icon}</span>}
    loading={loading && { ...(typeof loading === 'object' ? loading : {}), icon: spinner }} />;
}
