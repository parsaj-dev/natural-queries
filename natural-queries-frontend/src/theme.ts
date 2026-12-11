import { createTheme, type MantineColorsTuple } from '@mantine/core';

// Aquifer blue, the one interactive colour. Shade 7 is the light-scheme
// primary (#0E6BA8), shade 4 the dark-scheme primary.
const aquifer: MantineColorsTuple = [
  '#e9f4fb',
  '#d0e6f4',
  '#a3cdea',
  '#74b3e0',
  '#5bb0e6',
  '#3a93cf',
  '#1f7dbb',
  '#0e6ba8',
  '#0a5a8f',
  '#064a77',
];

export const theme = createTheme({
  colors: { aquifer },
  primaryColor: 'aquifer',
  primaryShade: { light: 7, dark: 4 },
  defaultRadius: 4,
  cursorType: 'pointer',
  fontFamily: "'Archivo Variable', system-ui, sans-serif",
  fontFamilyMonospace: "'JetBrains Mono Variable', ui-monospace, 'SF Mono', Menlo, monospace",
  headings: {
    fontFamily: "'Archivo Variable', system-ui, sans-serif",
    fontWeight: '650',
  },
});
