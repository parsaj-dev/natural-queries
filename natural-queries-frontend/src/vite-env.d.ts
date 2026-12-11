/// <reference types="vite/client" />

interface ImportMetaEnv {
  // Base URL of the FastAPI backend. Defaults to http://localhost:8000 in dev.
  readonly VITE_API_URL?: string;
  // Day of the source download the data was built from (YYYY-MM-DD), set by the deploy.
  readonly VITE_DATA_DATE?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}

declare module '@fontsource-variable/archivo/wdth.css';
declare module '@fontsource-variable/jetbrains-mono';
