/**
 * "Die URL ist der Zustand" (Abschnitt 28.5): filters, selection, level, repo filter and the open drawer
 * (`?finding=<fp>`, `?entity=<id>`) live in the query string, so every state is deep-linkable and the back
 * button works.
 */
import { useCallback } from "react";
import { useSearchParams } from "react-router";

export type UrlStateUpdate = Record<string, string | null | undefined>;

export function useUrlState<K extends string>(keys: readonly K[]): [Record<K, string | null>, (update: UrlStateUpdate, options?: { replace?: boolean }) => void] {
  const [params, setParams] = useSearchParams();
  const values = Object.fromEntries(keys.map((k) => [k, params.get(k)])) as Record<K, string | null>;
  const update = useCallback(
    (changes: UrlStateUpdate, options?: { replace?: boolean }) => {
      setParams(
        (current) => {
          const next = new URLSearchParams(current);
          for (const [key, value] of Object.entries(changes)) {
            if (value === null || value === undefined || value === "") next.delete(key);
            else next.set(key, value);
          }
          return next;
        },
        { replace: options?.replace ?? false },
      );
    },
    [setParams],
  );
  return [values, update];
}

/** The global drawer parameters (Abschnitt 17.2). */
export function useDrawerState() {
  const [state, set] = useUrlState(["finding", "entity"] as const);
  return {
    finding: state.finding,
    entity: state.entity,
    openFinding: (fingerprint: string) => set({ finding: fingerprint, entity: null }),
    openEntity: (entityId: string) => set({ entity: entityId, finding: null }),
    close: () => set({ finding: null, entity: null }),
  };
}
