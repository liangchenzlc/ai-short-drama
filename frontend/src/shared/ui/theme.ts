import { theme, type ThemeConfig } from 'antd';
import { studioPalette } from './studioPalette';

export function studioTheme(dark: boolean): ThemeConfig {
  const c = studioPalette(dark ? 'dark' : 'light');
  const css = getComputedStyle(document.documentElement);
  const px = (name: string) => parseFloat(css.getPropertyValue(`--${name}`));
  const boxShadow = 'var(--shadow-overlay)';
  const input = { colorBgContainer: c('inset'), activeBorderColor: c('focus'), hoverBorderColor: c('hover-line'), activeShadow: '0 0 0 2px color-mix(in srgb, var(--ui-ink) 9%, transparent)', paddingInline: 12 };
  return {
    algorithm: dark ? theme.darkAlgorithm : theme.defaultAlgorithm,
    token: {
      fontFamily: 'var(--studio-font)', fontSize: px('text-body'), fontSizeSM: px('text-label'), fontSizeLG: px('text-large'), fontSizeXL: px('text-section'),
      fontSizeHeading1: px('text-page'), fontSizeHeading2: px('text-section'), fontSizeHeading3: px('text-large'), fontSizeHeading4: px('text-large'), fontSizeHeading5: px('text-body'),
      borderRadiusXS: px('studio-radius-sm'), borderRadiusSM: px('studio-radius-sm'), borderRadius: px('studio-radius-md'), borderRadiusLG: px('studio-radius-lg'),
      controlHeight: px('control-height'), controlHeightSM: px('control-compact'), controlHeightLG: px('control-height'),
      colorPrimary: c('fill'), colorPrimaryHover: c('fill-hover'), colorPrimaryActive: c('fill-active'), colorPrimaryBg: c('selected'),
      colorLink: c('ink'), colorLinkHover: c('sub'), colorLinkActive: c('ink'),
      colorBgLayout: c('canvas'), colorBgContainer: c('surface'), colorBgElevated: c('raised'), colorBgContainerDisabled: c('inset'),
      colorText: c('ink'), colorTextSecondary: c('sub'), colorTextTertiary: c('placeholder'), colorTextPlaceholder: c('placeholder'), colorTextDisabled: c('disabled'), colorTextLightSolid: c('on-fill'),
      colorBorder: c('control'), colorBorderSecondary: c('line'), controlOutline: c('focus'),
      colorSuccess: c('success'), colorSuccessBg: c('success-bg'), colorWarning: c('warning'), colorWarningBg: c('warning-bg'),
      colorError: c('danger'), colorErrorBg: c('danger-bg'), colorInfo: c('info'), colorInfoBg: c('info-bg'),
      boxShadow, boxShadowSecondary: boxShadow, boxShadowTertiary: boxShadow,
      motionDurationFast: '0.07s', motionDurationMid: '0.12s', motionDurationSlow: '0.18s',
    },
    components: {
      Button: { primaryShadow: 'none', defaultShadow: 'none', dangerShadow: 'none', fontWeight: 500, paddingInline: 12,
        primaryColor: c('on-fill'), defaultBg: 'transparent', defaultHoverBg: c('hover'), defaultHoverColor: c('ink'), defaultHoverBorderColor: c('hover-line') },
      Checkbox: { colorWhite: c('on-fill') }, Radio: { colorWhite: c('on-fill') }, Switch: { handleBg: c('on-fill'), handleShadow: 'none' },
      Input: input, InputNumber: input,
      Dropdown: { controlItemBgActive: c('selected'), controlItemBgHover: c('hover') },
      Select: { colorBgContainer: c('inset'), optionSelectedBg: c('selected'), optionSelectedColor: c('ink'), optionSelectedFontWeight: 500, optionActiveBg: c('hover'), optionHeight: 32, optionPadding: '0 12px' },
      Segmented: { trackBg: c('inset'), itemSelectedBg: c('selected'), itemSelectedColor: c('ink') },
      Table: { headerBg: c('raised'), headerColor: c('sub'), rowHoverBg: c('hover'), cellPaddingBlock: 12 },
      Tooltip: { colorBgSpotlight: c('raised'), colorTextLightSolid: c('ink') },
      Modal: { borderRadiusLG: px('studio-radius-xl'), contentBg: c('raised'), headerBg: c('raised'), titleFontSize: 15 },
    },
  };
}
