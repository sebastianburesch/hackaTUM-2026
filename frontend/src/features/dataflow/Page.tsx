import { useTranslation } from "react-i18next";

import { FeaturePlaceholder } from "../../ui";

/** Placeholder of FE-14 – replace with the real page (Abschnitt 29). */
export default function Page() {
  const { t } = useTranslation("dataflow");
  return <FeaturePlaceholder module="fe-14" title={t("title")} />;
}
