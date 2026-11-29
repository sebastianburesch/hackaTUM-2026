import { useTranslation } from "react-i18next";
import { isRouteErrorResponse, Link, useRouteError } from "react-router";

import { Button, Card, EmptyState, ErrorState } from "../../ui";

/** 404 and route error boundary. */
export function NotFound() {
  const { t } = useTranslation();
  const error = useRouteError();
  if (error && !(isRouteErrorResponse(error) && error.status === 404)) {
    return (
      <div className="mx-auto max-w-3xl p-8">
        <ErrorState error={error} />
      </div>
    );
  }
  return (
    <Card>
      <EmptyState
        title={t("state.notFound")}
        action={
          <Link to="/">
            <Button>{t("nav.projects")}</Button>
          </Link>
        }
      />
    </Card>
  );
}
