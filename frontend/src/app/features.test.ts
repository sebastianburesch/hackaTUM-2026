import { Boxes } from "lucide-react";

import type { FeatureModule } from "./contracts";
import { buildRegistry, FeatureContractError, navHref, registry } from "./features";

const page = { lazy: async () => ({ Component: () => null }) };

describe("feature registry", () => {
  it("discovers every feature folder and validates the contract", () => {
    const names = registry.modules.map((m) => m.name);
    for (const expected of ["overview", "architecture", "finding-drawer", "entity-drawer", "search", "projects", "run", "compare", "system", "admin", "ide"]) {
      expect(names).toContain(expected);
    }
    expect(registry.slots.findingDrawer).toBeDefined();
    expect(registry.slots.entityDrawer).toBeDefined();
    expect(registry.slots.commandPalette).toBeDefined();
  });

  it("orders navigation by `order`", () => {
    const orders = registry.nav.map((n) => n.order);
    expect([...orders].sort((a, b) => a - b)).toEqual(orders);
    expect(registry.nav[0]?.key).toBe("overview");
  });

  it("rejects duplicate routes", () => {
    const a: FeatureModule = { id: "fe-03", name: "a", routes: [{ path: "x", ...page }] };
    const b: FeatureModule = { id: "fe-04", name: "b", routes: [{ path: "x", ...page }] };
    expect(() => buildRegistry([a, b])).toThrow(FeatureContractError);
  });

  it("rejects a slot provided twice", () => {
    const slot = { commandPalette: registry.slots.commandPalette };
    expect(() => buildRegistry([{ id: "fe-13", name: "a", slots: slot }, { id: "fe-13", name: "b", slots: slot }])).toThrow(/slot commandPalette/);
  });

  it("rejects duplicate nav keys and bad module ids", () => {
    const nav = { key: "k", labelKey: "common:nav.overview", icon: Boxes, order: 1, to: "k" };
    expect(() => buildRegistry([{ id: "fe-01", name: "a", nav }, { id: "fe-02", name: "b", nav }])).toThrow(/nav key k/);
    expect(() => buildRegistry([{ id: "be-01", name: "a" }])).toThrow(/invalid module id/);
  });

  it("resolves nav targets", () => {
    const base = { key: "k", labelKey: "x", icon: Boxes, order: 1 };
    expect(navHref({ ...base, to: "" }, { pid: "p", aid: "a" })).toBe("/projects/p/a/a");
    expect(navHref({ ...base, to: "hotspots" }, { pid: "p", aid: "a" })).toBe("/projects/p/a/a/hotspots");
    expect(navHref({ ...base, to: "hotspots" }, {})).toBeNull();
    expect(navHref({ ...base, to: "/projects/:pid/compare", absolute: true }, { pid: "p" })).toBe("/projects/p/compare");
    expect(navHref({ ...base, to: "/projects/:pid/compare", absolute: true }, {})).toBeNull();
    expect(navHref({ ...base, to: "/settings", absolute: true }, {})).toBe("/settings");
  });
});
