// Raster drawing and AntD color algorithms need resolved values, not CSS var() strings.
export function studioPalette(mode: 'light' | 'dark') {
  const style = getComputedStyle(document.documentElement);
  return (role: string) => style.getPropertyValue(`--ui-${mode}-${role}`).trim();
}
