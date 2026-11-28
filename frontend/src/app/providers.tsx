/** Global providers: TanStack Query (server state), i18n, tooltips. */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import * as Tooltip from "@radix-ui/react-tooltip";
import type { ReactNode } from "react";
import { I18nextProvider } from "react-i18next";

import { ApiError } from "../lib/api";
import i18n from "../lib/i18n";

export function createQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        refetchOnWindowFocus: false,
        // Client errors (4xx) are final; retry only transient failures.
        retry: (failureCount, error) => !(error instanceof ApiError && error.status < 500) && failureCount < 2,
      },
    },
  });
}

export function Providers({ client, children }: { client: QueryClient; children: ReactNode }) {
  return (
    <QueryClientProvider client={client}>
      <I18nextProvider i18n={i18n}>
        <Tooltip.Provider delayDuration={300}>{children}</Tooltip.Provider>
      </I18nextProvider>
    </QueryClientProvider>
  );
}
