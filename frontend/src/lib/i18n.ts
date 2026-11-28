/**
 * i18n (Abschnitt 17.6): one namespace per feature (`src/locales/<lang>/<feature>.json`) plus `common`.
 * German is the default, English is prepared. No hard-coded UI texts – always `t("<ns>:<key>")`.
 */
import i18n from "i18next";
import { initReactI18next } from "react-i18next";

type Bundle = Record<string, unknown>;
const files = import.meta.glob<Bundle>("../locales/*/*.json", { eager: true, import: "default" });

const resources: Record<string, Record<string, Bundle>> = {};
for (const [path, bundle] of Object.entries(files)) {
  const match = /locales\/(\w+)\/([\w-]+)\.json$/.exec(path);
  if (!match) continue;
  const [, lang = "de", ns = "common"] = match;
  resources[lang] = { ...(resources[lang] ?? {}), [ns]: bundle };
}

const stored = (() => {
  try {
    return localStorage.getItem("reposcope-lang");
  } catch {
    return null;
  }
})();

void i18n.use(initReactI18next).init({
  resources,
  lng: stored ?? "de",
  fallbackLng: "de",
  defaultNS: "common",
  ns: Object.keys(resources.de ?? { common: {} }),
  interpolation: { escapeValue: false },
  returnNull: false,
});

export default i18n;
