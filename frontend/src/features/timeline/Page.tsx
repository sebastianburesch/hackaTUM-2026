import { useTranslation } from "react-i18next";

import { FeaturePlaceholder } from "../../ui";

/** Placeholder of FE-08 – replace with the real page (Abschnitt 29). */
export default function Page() {
  const { t } = useTranslation("timeline");
  return <FeaturePlaceholder module="fe-08" title={t("title")} />;
}
