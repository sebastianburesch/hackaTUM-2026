import { useTranslation } from "react-i18next";

import { FeaturePlaceholder } from "../../ui";

/** Placeholder of FE-16 – replace with the real page (Abschnitt 29). */
export default function Page() {
  const { t } = useTranslation("sql");
  return <FeaturePlaceholder module="fe-16" title={t("title")} />;
}
