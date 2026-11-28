import { useTranslation } from "react-i18next";

import { FeaturePlaceholder } from "../../ui";

/** Placeholder of FE-15 – replace with the real page (Abschnitt 29). */
export default function Page() {
  const { t } = useTranslation("system");
  return <FeaturePlaceholder module="fe-15" title={t("title")} />;
}
