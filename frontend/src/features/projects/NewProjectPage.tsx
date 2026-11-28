import { CheckCircle2, Plus, Trash2, XCircle } from "lucide-react";
import { useMemo, useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { useNavigate, useSearchParams } from "react-router";

import { Button, Card, PageHeader, Toggle } from "../../ui";
import { runTarget, useCreateProject, type RepoIn } from "./api";
import { EXAMPLES } from "./examples";
import { parseRepoUrl, REPO_KEY_RE, suggestKey } from "./repo-url";

type Role = NonNullable<RepoIn["role"]>;
const ROLES: Role[] = ["frontend", "backend", "library", "service", "monorepo", "other"];

interface Row {
  id: number;
  url: string;
  key: string;
  role: Role | "";
}

let nextId = 1;
const emptyRow = (): Row => ({ id: nextId++, url: "", key: "", role: "" });

/** "Projekt anlegen" (FE-01): name + one or more URLs with live validation, owner/repo preview, role and options. */
export default function NewProjectPage() {
  const { t } = useTranslation("projects");
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const example = EXAMPLES.find((e) => e.id === params.get("example"));
  const [name, setName] = useState(example?.name ?? "");
  const [rows, setRows] = useState<Row[]>(() =>
    example ? example.repos.map((r) => ({ id: nextId++, url: r.url, key: r.key ?? "", role: r.role ?? "" })) : [emptyRow()],
  );
  const [llm, setLlm] = useState(false);
  const [cutoff, setCutoff] = useState("2025-03-01");
  const [touched, setTouched] = useState(false);
  const create = useCreateProject();

  const parsed = useMemo(() => rows.map((row) => parseRepoUrl(row.url)), [rows]);
  const keys = useMemo(() => {
    const taken = new Set<string>();
    return rows.map((row, i) => {
      const p = parsed[i];
      const key = row.key.trim() || (p?.ok ? suggestKey(p.repo, taken) : "");
      taken.add(key);
      return key;
    });
  }, [rows, parsed]);
  const duplicateKey = (i: number) => keys[i] !== "" && keys.indexOf(keys[i] ?? "") !== i;
  const keyInvalid = (i: number) => (rows[i]?.key.trim() ? !REPO_KEY_RE.test(rows[i]?.key.trim() ?? "") : false) || duplicateKey(i);
  const valid = name.trim() !== "" && parsed.every((p) => p.ok) && rows.every((_, i) => !keyInvalid(i));

  const update = (id: number, change: Partial<Row>) => setRows((current) => current.map((r) => (r.id === id ? { ...r, ...change } : r)));

  const submit = (event: FormEvent) => {
    event.preventDefault();
    setTouched(true);
    if (!valid) return;
    const repos: RepoIn[] = rows.map((row, i) => ({ url: row.url.trim(), key: keys[i] || null, role: row.role || null }));
    create.mutate(
      { body: { name: name.trim(), repos }, settings: { llm, cutoffDate: cutoff || null } },
      {
        onSuccess: ({ project, run }) => {
          const job = runTarget(run);
          void navigate(job ? `/runs/${job}` : `/projects/${project.id}`);
        },
      },
    );
  };

  return (
    <form onSubmit={submit} className="mx-auto max-w-3xl space-y-6" noValidate>
      <PageHeader title={t("new")} subtitle={t("newSubtitle")} />
      <Card className="space-y-4">
        <label className="block">
          <span className="text-small font-semibold text-fg">{t("form.name")}</span>
          <input
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder={t("form.namePlaceholder")}
            aria-invalid={touched && !name.trim()}
            className="mt-1 h-10 w-full rounded-md border border-border bg-surface px-3 text-body text-fg"
          />
          {touched && !name.trim() ? <span className="mt-1 block text-caption text-danger-text">{t("form.nameRequired")}</span> : null}
        </label>
      </Card>

      <Card className="space-y-4">
        <div className="flex items-center justify-between">
          <h2 className="text-h3 text-fg">{t("form.repos")}</h2>
          <Button size="sm" onClick={() => setRows((r) => [...r, emptyRow()])}>
            <Plus aria-hidden />
            {t("form.addRepo")}
          </Button>
        </div>
        <p className="text-small text-fg-secondary">{t("form.reposHint")}</p>
        {rows.map((row, i) => {
          const p = parsed[i];
          const showError = (touched || row.url !== "") && p && !p.ok;
          return (
            <div key={row.id} className="space-y-2 rounded-md border border-border p-3">
              <div className="flex gap-2">
                <input
                  value={row.url}
                  onChange={(e) => update(row.id, { url: e.target.value })}
                  placeholder="https://github.com/owner/repo"
                  aria-label={t("form.url")}
                  aria-invalid={Boolean(showError)}
                  className="h-10 min-w-0 flex-1 rounded-md border border-border bg-surface px-3 font-mono text-small text-fg"
                />
                {rows.length > 1 ? (
                  <Button size="icon" variant="secondary" aria-label={t("form.removeRepo")} onClick={() => setRows((r) => r.filter((x) => x.id !== row.id))}>
                    <Trash2 aria-hidden />
                  </Button>
                ) : null}
              </div>
              <div className="flex flex-wrap items-center gap-3 text-caption">
                {p?.ok ? (
                  <span className="inline-flex items-center gap-1 text-success-text">
                    <CheckCircle2 aria-hidden className="size-3.5" />
                    {p.host} · <strong className="font-mono">{p.slug}</strong>
                  </span>
                ) : showError && p ? (
                  <span className="inline-flex items-center gap-1 text-danger-text">
                    <XCircle aria-hidden className="size-3.5" />
                    {t(`urlError.${p.error}`)}
                  </span>
                ) : null}
                <label className="ml-auto inline-flex items-center gap-1 text-fg-secondary">
                  {t("form.key")}
                  <input
                    value={row.key}
                    onChange={(e) => update(row.id, { key: e.target.value })}
                    placeholder={keys[i] || "backend"}
                    aria-invalid={keyInvalid(i)}
                    className="h-8 w-36 rounded-sm border border-border bg-surface px-2 font-mono text-fg"
                  />
                </label>
                <label className="inline-flex items-center gap-1 text-fg-secondary">
                  {t("form.role")}
                  <select value={row.role} onChange={(e) => update(row.id, { role: e.target.value as Role | "" })} className="h-8 rounded-sm border border-border bg-surface px-2 text-fg">
                    <option value="">{t("role.auto")}</option>
                    {ROLES.map((role) => (
                      <option key={role} value={role}>
                        {t(`role.${role}`)}
                      </option>
                    ))}
                  </select>
                </label>
              </div>
              {keyInvalid(i) ? <p className="text-caption text-danger-text">{duplicateKey(i) ? t("form.keyDuplicate") : t("form.keyInvalid")}</p> : null}
            </div>
          );
        })}
        {rows.length > 1 ? <p className="text-caption text-fg-secondary">{t("form.systemHint")}</p> : null}
      </Card>

      <Card className="space-y-3">
        <h2 className="text-h3 text-fg">{t("form.options")}</h2>
        <label className="flex flex-wrap items-center gap-2 text-small text-fg">
          {t("form.cutoff")}
          <input type="date" value={cutoff} onChange={(e) => setCutoff(e.target.value)} className="h-8 rounded-sm border border-border bg-surface px-2 text-fg" />
          <span className="text-caption text-fg-secondary">{t("form.cutoffHint")}</span>
        </label>
        <Toggle pressed={llm} onChange={setLlm} label={t("form.llm")} />
      </Card>

      {create.error ? (
        <p role="alert" className="text-small text-danger-text">
          {create.error.message}
        </p>
      ) : null}
      <div className="flex justify-end gap-2">
        <Button onClick={() => void navigate("/")}>{t("cancel")}</Button>
        <Button type="submit" variant="primary" disabled={create.isPending || (touched && !valid)}>
          {t("form.submit")}
        </Button>
      </div>
    </form>
  );
}
