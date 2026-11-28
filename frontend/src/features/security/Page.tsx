import { useTranslation } from "react-i18next";

import { FeaturePlaceholder } from "../../ui";

/** Placeholder of FE-06 – replace with the real page (Abschnitt 29). */
export default function Page() {
  const { t } = useTranslation("security");
  return <FeaturePlaceholder module="fe-06" title={t("title")} />;
}
