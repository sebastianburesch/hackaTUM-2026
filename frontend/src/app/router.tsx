/**
 * Route tree (Abschnitt 28.2). Global routes come from `FeatureModule.globalRoutes`, analysis routes from
 * `FeatureModule.routes` (mounted below `/projects/:pid/a/:aid`). The shell owns only the frame,
 * `/projects/:pid` (redirect) and the 404.
 */
import { createBrowserRouter, type RouteObject } from "react-router";

import { LoadingState } from "../ui";
import { registry } from "./features";
import { AnalysisLayout } from "./layout/AnalysisLayout";
import { AppShell } from "./layout/AppShell";
import { NotFound } from "./layout/NotFound";
import { ProjectRedirect } from "./layout/ProjectRedirect";

export function buildRoutes(): RouteObject[] {
  const globalRoutes = registry.modules.flatMap((m) => m.globalRoutes ?? []);
  const analysisRoutes = registry.modules.flatMap((m) => m.routes ?? []);
  return [
    {
      path: "/",
      element: <AppShell />,
      errorElement: <NotFound />,
      hydrateFallbackElement: <LoadingState rows={4} />,
      children: [
        ...globalRoutes,
        { path: "projects/:pid", element: <ProjectRedirect /> },
        { path: "projects/:pid/a/:aid", element: <AnalysisLayout />, children: analysisRoutes },
        { path: "*", element: <NotFound /> },
      ],
    },
  ];
}

export function createRouter() {
  return createBrowserRouter(buildRoutes());
}
