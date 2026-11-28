/**
 * Feature registry (Abschnitt 17.3). Every `src/features/<name>/index.ts` exporting `feature` is picked up
 * automatically – a new module needs no change to the shell. The registry validates the contract at start-up
 * (unique names, routes and nav keys; each slot provided by exactly one feature) so integration errors are
 * loud and early instead of silently shadowed routes.
 */
import type { EntityDetailSection, FeatureModule, FeatureNav, FeatureSlots, FindingDetailSection, PaletteCommand } from "./contracts";

export interface FeatureRegistry {
  modules: FeatureModule[];
  nav: (FeatureNav & { feature: string })[];
  commands: PaletteCommand[];
  drawerSections: FindingDetailSection[];
  entitySections: EntityDetailSection[];
  slots: FeatureSlots;
}

export class FeatureContractError extends Error {}

function routeKeys(module: FeatureModule, scope: "analysis" | "global"): string[] {
  const routes = scope === "analysis" ? module.routes : module.globalRoutes;
  return (routes ?? []).map((r) => `${scope}:${r.index ? "<index>" : (r.path ?? "")}`);
}

/** Build and validate the registry from a list of feature modules (pure; used by the shell and by tests). */
export function buildRegistry(modules: FeatureModule[]): FeatureRegistry {
  const names = new Set<string>();
  const routes = new Map<string, string>();
  const navKeys = new Map<string, string>();
  const commandIds = new Map<string, string>();
  const sectionIds = new Map<string, string>();
  const slots: FeatureSlots = {};
  const slotOwners: Partial<Record<keyof FeatureSlots, string>> = {};

  const sorted = [...modules].sort((a, b) => a.name.localeCompare(b.name));
  for (const module of sorted) {
    if (!/^fe-\d{2}$/.test(module.id)) throw new FeatureContractError(`feature ${module.name}: invalid module id ${module.id}`);
    if (names.has(module.name)) throw new FeatureContractError(`duplicate feature name ${module.name}`);
    names.add(module.name);
    for (const key of [...routeKeys(module, "analysis"), ...routeKeys(module, "global")]) {
      const owner = routes.get(key);
      if (owner) throw new FeatureContractError(`route ${key} registered by ${owner} and ${module.name}`);
      routes.set(key, module.name);
    }
    if (module.nav) {
      const owner = navKeys.get(module.nav.key);
      if (owner) throw new FeatureContractError(`nav key ${module.nav.key} registered by ${owner} and ${module.name}`);
      navKeys.set(module.nav.key, module.name);
    }
    for (const command of module.commands ?? []) {
      const owner = commandIds.get(command.id);
      if (owner) throw new FeatureContractError(`command ${command.id} registered by ${owner} and ${module.name}`);
      commandIds.set(command.id, module.name);
    }
    for (const section of [...(module.drawerSections ?? []), ...(module.entitySections ?? [])]) {
      const owner = sectionIds.get(section.id);
      if (owner) throw new FeatureContractError(`drawer section ${section.id} registered by ${owner} and ${module.name}`);
      sectionIds.set(section.id, module.name);
    }
    for (const [slot, component] of Object.entries(module.slots ?? {}) as [keyof FeatureSlots, FeatureSlots[keyof FeatureSlots]][]) {
      if (!component) continue;
      const owner = slotOwners[slot];
      if (owner) throw new FeatureContractError(`slot ${slot} provided by ${owner} and ${module.name}`);
      slotOwners[slot] = module.name;
      (slots as Record<string, unknown>)[slot] = component;
    }
  }

  return {
    modules: sorted,
    nav: sorted.flatMap((m) => (m.nav ? [{ ...m.nav, feature: m.name }] : [])).sort((a, b) => a.order - b.order || a.key.localeCompare(b.key)),
    commands: sorted.flatMap((m) => m.commands ?? []),
    drawerSections: sorted.flatMap((m) => m.drawerSections ?? []).sort((a, b) => a.order - b.order),
    entitySections: sorted.flatMap((m) => m.entitySections ?? []).sort((a, b) => a.order - b.order),
    slots,
  };
}

const discovered = import.meta.glob<FeatureModule>("../features/*/index.ts", { eager: true, import: "feature" });

/** The registry of all features in this build. */
export const registry: FeatureRegistry = buildRegistry(Object.values(discovered));

/** Resolve a nav target to an absolute URL for the current analysis. */
export function navHref(nav: FeatureNav, params: { pid?: string; aid?: string }): string | null {
  if (nav.absolute) {
    if (nav.to.includes(":pid") && !params.pid) return null;
    if (nav.to.includes(":aid") && !params.aid) return null;
    return nav.to.replace(":pid", params.pid ?? "").replace(":aid", params.aid ?? "");
  }
  if (!params.pid || !params.aid) return null;
  const base = `/projects/${params.pid}/a/${params.aid}`;
  return nav.to ? `${base}/${nav.to}` : base;
}
