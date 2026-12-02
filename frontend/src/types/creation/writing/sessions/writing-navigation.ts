export interface NavigationBarrier {
  hasUnsettled(): boolean;
  confirmLeave?(): Promise<boolean>;
  flush(): Promise<boolean>;
  hasMemoryOnlyChanges?(): boolean;
}
