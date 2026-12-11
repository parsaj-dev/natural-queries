import { Suspense, lazy } from 'react';
import { createBrowserRouter, Navigate, RouterProvider } from 'react-router-dom';
import { LoadingOverlay } from '@mantine/core';

// Lazy load components
const AppShellLayout = lazy(() => import('./components/Layout/AppShellLayout').then(module => ({
  default: module.AppShellLayout
})));

const AskPage = lazy(() => import('./pages/Ask.page').then(module => ({
  default: module.AskPage
})));

const AboutPage = lazy(() => import('./pages/About.page').then(module => ({
  default: module.AboutPage
})));

const StoryMode = lazy(() => import('./pages/StoryMode.page').then(module => ({
  default: module.StoryMode
})));

// Loading fallback component
const PageLoader = () => (
  <LoadingOverlay
    zIndex={1000}
    visible
    overlayProps={{ radius: 'sm', blur: 2 }}
    loaderProps={{ type: 'bars', size: 'md' }}
  />
);

// Wrap component with Suspense
const withSuspense = (Component: React.ComponentType) => (
  <Suspense fallback={<PageLoader />}>
    <Component />
  </Suspense>
);

// Create router with lazy-loaded routes
const router = createBrowserRouter([
  {
    path: '/',
    element: withSuspense(AppShellLayout),
    children: [
      { index: true, element: withSuspense(AskPage) },
      { path: 'learn/*', element: withSuspense(StoryMode) },
      { path: 'about', element: withSuspense(AboutPage) },
      // Old addresses, kept so existing links still land somewhere sensible.
      { path: 'playground', element: <Navigate to="/" replace /> },
      { path: 'story/*', element: <Navigate to="/learn" replace /> },
    ],
  },
]);

export function Router() {
  return <RouterProvider router={router} />;
}
