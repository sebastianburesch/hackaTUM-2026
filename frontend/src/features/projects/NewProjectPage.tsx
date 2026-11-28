import { useTranslation } from "react-i18next";

import { FeaturePlaceholder } from "../../ui";

/** Placeholder of FE-01 ("Projekt anlegen" with live validation, Abschnitt 29). */
export default function NewProjectPage() {
  const { t } = useTranslation("projects");
  return <FeaturePlaceholder module="fe-01" title={t("new")} />;
}
