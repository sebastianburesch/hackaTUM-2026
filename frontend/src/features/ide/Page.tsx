import { useTranslation } from "react-i18next";

import { FeaturePlaceholder } from "../../ui";

/** Placeholder of FE-12 – replace with the real page (Abschnitt 29). */
export default function Page() {
  const { t } = useTranslation("ide");
  return <FeaturePlaceholder module="fe-12" title={t("title")} />;
}
