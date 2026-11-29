import "@fontsource-variable/inter";
import "./styles/app.css";

import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { RouterProvider } from "react-router";

import { createQueryClient, Providers } from "./app/providers";
import { createRouter } from "./app/router";
import i18n from "./lib/i18n";

document.documentElement.lang = i18n.language;
const root = document.getElementById("root");
if (!root) throw new Error("#root missing");
createRoot(root).render(
  <StrictMode>
    <Providers client={createQueryClient()}>
      <RouterProvider router={createRouter()} />
    </Providers>
  </StrictMode>,
);
