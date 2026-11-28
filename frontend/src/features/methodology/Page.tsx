import { useTranslation } from "react-i18next";

import { FeaturePlaceholder } from "../../ui";

/** Placeholder of FE-11 – replace with the real page (Abschnitt 29). */
export default function Page() {
  const { t } = useTranslation("methodology");
  return <FeaturePlaceholder module="fe-11" title={t("title")} />;
}
