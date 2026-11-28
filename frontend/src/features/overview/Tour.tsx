/**
 * Guided tour (FE-02 Punkt 7) for first-time users: Note → Zuerst beheben → Modulkarte → Datenfluss → Vergleich
 * vor/nach KI. Switchable; state in localStorage. Texts live in the `tour` namespace; `?tour=1` restarts it
 * (palette command of the `tour` feature).
 */
import { X } from "lucide-react";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import { useUrlState } from "../../lib/url-state";
import { Button } from "../../ui";

export const TOUR_STORAGE_KEY = "reposcope.tour.v1";
const STEPS = ["grade", "fix-first", "map", "dataflow", "compare"] as const;
type Step = (typeof STEPS)[number];

function readDone(): boolean {
  try {
    return localStorage.getItem(TOUR_STORAGE_KEY) === "done";
  } catch {
    return true;
  }
}

export function Tour({ base, projectId }: { base: string; projectId: string }) {
  const { t } = useTranslation("tour");
  const [{ tour }, setUrl] = useUrlState(["tour"] as const);
  const [index, setIndex] = useState<number | null>(() => (tour === "1" || !readDone() ? 0 : null));

  useEffect(() => {
    if (tour === "1") setIndex(0);
  }, [tour]);

  const step: Step | undefined = index === null ? undefined : STEPS[index];

  useEffect(() => {
    if (!step) return undefined;
    const target = document.querySelector<HTMLElement>(`[data-tour="${step}"]`);
    if (!target) return undefined;
    target.classList.add("ring-2", "ring-accent-400", "ring-offset-2");
    target.scrollIntoView?.({ block: "nearest", behavior: "smooth" });
    return () => target.classList.remove("ring-2", "ring-accent-400", "ring-offset-2");
  }, [step]);

  if (!step || index === null) return null;

  const close = () => {
    try {
      localStorage.setItem(TOUR_STORAGE_KEY, "done");
    } catch {
      /* private mode: tour simply shows again */
    }
    setIndex(null);
    if (tour) setUrl({ tour: null }, { replace: true });
  };
  const link = step === "dataflow" ? `${base}/dataflow` : step === "compare" ? `/projects/${projectId}/compare?preset=ai-march-2025` : step === "map" ? `${base}/architecture` : null;

  return (
    <aside role="dialog" aria-label={t("title")} className="card fixed right-6 bottom-6 z-40 w-80 space-y-3 p-4 shadow-lg">
      <div className="flex items-start justify-between gap-2">
        <p className="text-overline uppercase text-fg-secondary">{t("progress", { step: index + 1, total: STEPS.length })}</p>
        <button type="button" onClick={close} aria-label={t("close")} className="text-fg-secondary hover:text-fg">
          <X aria-hidden className="size-4" />
        </button>
      </div>
      <h2 className="text-h3 text-fg">{t(`steps.${step}.title`)}</h2>
      <p className="text-small text-fg-secondary">{t(`steps.${step}.body`)}</p>
      {link ? (
        <Link to={link} onClick={close} className="inline-block text-small font-semibold text-link hover:underline">
          {t(`steps.${step}.link`)}
        </Link>
      ) : null}
      <div className="flex items-center justify-between gap-2">
        <Button size="sm" variant="ghost" onClick={close}>
          {t("skip")}
        </Button>
        <div className="flex gap-2">
          {index > 0 ? (
            <Button size="sm" onClick={() => setIndex(index - 1)}>
              {t("back")}
            </Button>
          ) : null}
          <Button size="sm" variant="primary" onClick={() => (index + 1 < STEPS.length ? setIndex(index + 1) : close())}>
            {index + 1 < STEPS.length ? t("next") : t("done")}
          </Button>
        </div>
      </div>
    </aside>
  );
}
