/**
 * i18n: one namespace per feature (`src/locales/en/<feature>.json`) plus `common`. The UI is English only.
 */
import i18n from "i18next";
import { initReactI18next } from "react-i18next";

type Bundle = Record<string, unknown>;
const files = import.meta.glob<Bundle>("../locales/en/*.json", { eager: true, import: "default" });

const en: Record<string, Bundle> = {};
for (const [path, bundle] of Object.entries(files)) {
  const match = /locales\/en\/([\w-]+)\.json$/.exec(path);
  if (match?.[1]) en[match[1]] = bundle;
}

void i18n.use(initReactI18next).init({
  resources: { en },
  lng: "en",
  fallbackLng: "en",
  defaultNS: "common",
  ns: Object.keys(en),
  interpolation: { escapeValue: false },
  returnNull: false,
});

export default i18n;
