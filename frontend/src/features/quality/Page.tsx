import { useTranslation } from "react-i18next";

import { FeaturePlaceholder } from "../../ui";

/** Placeholder of FE-05 – replace with the real page (Abschnitt 29). */
export default function Page() {
  const { t } = useTranslation("quality");
  return <FeaturePlaceholder module="fe-05" title={t("title")} />;
}
