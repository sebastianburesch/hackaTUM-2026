import { useTranslation } from "react-i18next";

import { FeaturePlaceholder } from "../../ui";

/** Placeholder of FE-07 – replace with the real page (Abschnitt 29). */
export default function Page() {
  const { t } = useTranslation("team");
  return <FeaturePlaceholder module="fe-07" title={t("title")} />;
}
