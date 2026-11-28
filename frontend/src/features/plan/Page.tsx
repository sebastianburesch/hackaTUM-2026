import { useTranslation } from "react-i18next";

import { FeaturePlaceholder } from "../../ui";

/** Placeholder of FE-09 – replace with the real page (Abschnitt 29). */
export default function Page() {
  const { t } = useTranslation("plan");
  return <FeaturePlaceholder module="fe-09" title={t("title")} />;
}
