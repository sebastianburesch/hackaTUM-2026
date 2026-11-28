import { useTranslation } from "react-i18next";

import { FeaturePlaceholder } from "../../ui";

/** Placeholder of FE-03 – replace with the real page (Abschnitt 29). */
export default function Page() {
  const { t } = useTranslation("architecture");
  return <FeaturePlaceholder module="fe-03" title={t("title")} />;
}
