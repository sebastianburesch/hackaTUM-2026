import { useTranslation } from "react-i18next";

import { FeaturePlaceholder } from "../../ui";

/** Placeholder of FE-04 – replace with the real page (Abschnitt 29). */
export default function Page() {
  const { t } = useTranslation("hotspots");
  return <FeaturePlaceholder module="fe-04" title={t("title")} />;
}
