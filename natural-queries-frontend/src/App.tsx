import '@mantine/core/styles.css';
import './global.css';
import { MantineProvider } from '@mantine/core';
import { SchemaProvider } from './contexts/SchemaContext';
import { Router } from './Router';
import { theme } from './theme';

export default function App() {
  return (
    <MantineProvider theme={theme} defaultColorScheme="auto">
      <SchemaProvider>
        <Router />
      </SchemaProvider>
    </MantineProvider>
  );
}
