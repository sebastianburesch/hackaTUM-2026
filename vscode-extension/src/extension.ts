/**
 * RepoScope VS Code extension (EX-04): explore the critical places of the local codebase from analysis results.
 * Diagnostics, CodeLens, hover, file decorations, gutter markers, tree view and commands. Reads results only.
 */
import * as path from "node:path";
import * as vscode from "vscode";

import { ApiError, createApi } from "./api";
import * as git from "./git";
import { atLeast, byPath, codeLensTitle, type EditorFinding, type Severity, type Span } from "./model";
import { findByText, parseHunks, remapRange } from "./remap";
import { loadFromServer, loadOffline, NoProjectError, type Session } from "./session";

const TOKEN_KEY = "reposcope.apiToken";
const SEVERITY_COLOR: Record<Severity, string> = { critical: "reposcope.severityCritical", high: "reposcope.severityHigh", medium: "reposcope.severityMedium", low: "reposcope.severityLow", info: "reposcope.severityLow" };
const SEVERITY_LEVEL: Record<Severity, vscode.DiagnosticSeverity> = {
  critical: vscode.DiagnosticSeverity.Error,
  high: vscode.DiagnosticSeverity.Warning,
  medium: vscode.DiagnosticSeverity.Warning,
  low: vscode.DiagnosticSeverity.Information,
  info: vscode.DiagnosticSeverity.Hint,
};

interface Placed {
  finding: EditorFinding;
  range: vscode.Range | null;
  stale: boolean;
}

class State {
  session: Session | null = null;
  private placed = new Map<string, Placed[]>();
  private snippetCache = new Map<string, string | null>();
  readonly changed = new vscode.EventEmitter<void>();

  constructor(private readonly context: vscode.ExtensionContext) {}

  config() {
    const c = vscode.workspace.getConfiguration("reposcope");
    return { serverUrl: c.get<string>("serverUrl", "http://localhost:8080"), showCodeLens: c.get<boolean>("showCodeLens", true), minSeverity: c.get<Severity>("minSeverity", "low"), source: c.get<string>("source", "server") };
  }

  async api() {
    return createApi(this.config().serverUrl, await this.context.secrets.get(TOKEN_KEY));
  }

  visibleFindings(): EditorFinding[] {
    const min = this.config().minSeverity;
    return (this.session?.findings ?? []).filter((f) => atLeast(f.severity, min));
  }

  async refresh(): Promise<void> {
    const folder = vscode.workspace.workspaceFolders?.[0];
    if (!folder) return;
    const root = await git.repoRoot(folder.uri.fsPath);
    if (!root) return;
    const { source } = this.config();
    try {
      this.session = source && source !== "server" ? await loadOffline(root, source) : await loadFromServer(await this.api(), root);
    } catch (error) {
      this.session = null;
      if (error instanceof NoProjectError) {
        const choice = await vscode.window.showInformationMessage(`${error.message}.`, "Projekt anlegen und analysieren");
        if (choice) await vscode.env.openExternal(vscode.Uri.parse(`${this.config().serverUrl.replace(/\/+$/, "")}/projects/new`));
      } else {
        void vscode.window.showWarningMessage(`RepoScope: ${error instanceof ApiError ? `${error.status} – ${error.message}` : String(error)}`);
      }
    }
    this.placed.clear();
    this.changed.fire();
  }

  /** Findings of a document with ranges remapped to the working tree (cached per document version). */
  async placedFor(doc: vscode.TextDocument): Promise<Placed[]> {
    const s = this.session;
    if (!s || doc.uri.scheme !== "file") return [];
    const rel = path.relative(s.root, doc.uri.fsPath).split(path.sep).join("/");
    const key = `${rel}@${doc.version}`;
    const cached = this.placed.get(key);
    if (cached) return cached;
    const entries = byPath(this.visibleFindings()).get(rel) ?? [];
    let remap: (span: Span) => Promise<{ start: number; end: number } | null> = async (span) => ({ start: span.startLine, end: span.endLine });
    if (s.analyzedSha && !s.offline) {
      if (await git.hasCommit(s.root, s.analyzedSha)) {
        const hunks = parseHunks(await git.diffSince(s.root, s.analyzedSha, rel));
        remap = async (span) => remapRange(span.startLine, span.endLine, hunks);
      } else {
        // Analysed SHA missing locally: match by the highlighted source line of the finding's snippet.
        const lines = doc.getText().split(/\r?\n/);
        remap = async (span) => {
          const text = await this.snippetLine(span);
          const line = text ? findByText(lines, text, span.startLine) : null;
          return line === null ? null : { start: line, end: line + (span.endLine - span.startLine) };
        };
      }
    }
    const result: Placed[] = [];
    for (const { finding, span } of entries) {
      const r = await remap(span);
      const valid = r && r.start >= 1 && r.end <= doc.lineCount;
      result.push({ finding, range: valid ? new vscode.Range(r.start - 1, 0, r.end - 1, Number.MAX_SAFE_INTEGER) : null, stale: !valid });
    }
    this.placed.set(key, result);
    return result;
  }

  private async snippetLine(span: Span): Promise<string | null> {
    const s = this.session;
    const finding = s?.findings.find((f) => f.spans.includes(span));
    if (!s?.analysisId || !finding) return null;
    const key = `${finding.fingerprint}:${span.path}:${span.startLine}`;
    if (this.snippetCache.has(key)) return this.snippetCache.get(key) ?? null;
    let line: string | null = null;
    try {
      const detail = await (await this.api()).get<{ snippets: { span: Span; content: string; firstLine: number }[] }>(`/analyses/${s.analysisId}/findings/${finding.fingerprint}`);
      const snippet = detail.snippets.find((x) => x.span.path === span.path && x.span.startLine === span.startLine);
      line = snippet ? (snippet.content.split(/\r?\n/)[span.startLine - snippet.firstLine] ?? null) : null;
    } catch {
      line = null;
    }
    this.snippetCache.set(key, line);
    return line;
  }

  reportUrl(finding?: EditorFinding): string | null {
    const s = this.session;
    if (!s?.projectId || !s.analysisId) return null;
    const base = this.config().serverUrl.replace(/\/+$/, "");
    return finding ? `${base}/projects/${s.projectId}/a/${s.analysisId}/findings?finding=${finding.fingerprint}` : `${base}/projects/${s.projectId}/a/${s.analysisId}`;
  }
}

function message(f: EditorFinding): string {
  return [`${f.rank ? `#${f.rank} ` : ""}${f.title}`, ...f.facts.slice(0, 3).map((x) => `• ${x}`)].join("\n");
}

export function activate(context: vscode.ExtensionContext): void {
  const state = new State(context);
  const diagnostics = vscode.languages.createDiagnosticCollection("reposcope");
  const gutter = new Map<Severity, vscode.TextEditorDecorationType>(
    (["critical", "high", "medium", "low", "info"] as Severity[]).map((sev) => [
      sev,
      vscode.window.createTextEditorDecorationType({
        isWholeLine: true,
        borderWidth: "0 0 0 3px",
        borderStyle: "solid",
        borderColor: new vscode.ThemeColor(SEVERITY_COLOR[sev]),
        overviewRulerColor: new vscode.ThemeColor(SEVERITY_COLOR[sev]),
        overviewRulerLane: vscode.OverviewRulerLane.Right,
      }),
    ]),
  );
  context.subscriptions.push(diagnostics, ...gutter.values());

  const updateDocument = async (doc: vscode.TextDocument) => {
    const placed = await state.placedFor(doc);
    diagnostics.set(
      doc.uri,
      placed.map((p) => {
        const range = p.range ?? new vscode.Range(0, 0, 0, 0);
        const d = new vscode.Diagnostic(range, p.stale ? `[veraltet] ${message(p.finding)}` : message(p.finding), p.stale ? vscode.DiagnosticSeverity.Hint : SEVERITY_LEVEL[p.finding.severity]);
        d.source = "RepoScope";
        const url = state.reportUrl(p.finding);
        d.code = url ? { value: p.finding.ruleId, target: vscode.Uri.parse(url) } : p.finding.ruleId;
        return d;
      }),
    );
    for (const editor of vscode.window.visibleTextEditors.filter((e) => e.document === doc)) {
      for (const [sev, type] of gutter) editor.setDecorations(type, placed.filter((p) => p.range && p.finding.severity === sev).map((p) => p.range as vscode.Range));
    }
  };
  const updateAll = () => {
    diagnostics.clear();
    for (const doc of vscode.workspace.textDocuments) void updateDocument(doc);
  };

  // CodeLens
  const lensChanged = new vscode.EventEmitter<void>();
  context.subscriptions.push(
    vscode.languages.registerCodeLensProvider(
      { scheme: "file" },
      {
        onDidChangeCodeLenses: lensChanged.event,
        async provideCodeLenses(doc) {
          if (!state.config().showCodeLens) return [];
          const placed = await state.placedFor(doc);
          return placed
            .filter((p) => p.range && p.finding.spans[0] && p.range.start.line + 1 >= 1)
            .map((p) => new vscode.CodeLens(p.range as vscode.Range, { title: codeLensTitle(p.finding), command: "reposcope.showFinding", arguments: [p.finding.fingerprint] }));
        },
      },
    ),
  );

  // Hover
  context.subscriptions.push(
    vscode.languages.registerHoverProvider(
      { scheme: "file" },
      {
        async provideHover(doc, position) {
          const hits = (await state.placedFor(doc)).filter((p) => p.range?.contains(position));
          if (!hits.length) return undefined;
          const md = new vscode.MarkdownString(undefined, true);
          md.isTrusted = true;
          for (const { finding } of hits) {
            md.appendMarkdown(`**${finding.rank ? `#${finding.rank} · ` : ""}${finding.title}** \`${finding.ruleId}\`\n\n${finding.summary}\n\n`);
            for (const fact of finding.facts) md.appendMarkdown(`- ${fact}\n`);
            if (finding.impact) md.appendMarkdown(`\n*Erwartete Wirkung (Simulation):* ${finding.impact}`);
            if (finding.effort) md.appendMarkdown(` · *Aufwand* ${finding.effort}`);
            if (finding.judgement) md.appendMarkdown(`\n\n> ${finding.judgement}`);
            const url = state.reportUrl(finding);
            if (url) md.appendMarkdown(`\n\n[Im Report öffnen](${url})`);
            md.appendMarkdown("\n\n---\n\n");
          }
          return new vscode.Hover(md);
        },
      },
    ),
  );

  // File decorations (badge = number of findings, colour = worst severity)
  const decoChanged = new vscode.EventEmitter<vscode.Uri | vscode.Uri[] | undefined>();
  context.subscriptions.push(
    vscode.window.registerFileDecorationProvider({
      onDidChangeFileDecorations: decoChanged.event,
      provideFileDecoration(uri) {
        const s = state.session;
        if (!s) return undefined;
        const rel = path.relative(s.root, uri.fsPath).split(path.sep).join("/");
        const list = byPath(state.visibleFindings()).get(rel);
        if (!list?.length) return undefined;
        const worst = list.map((x) => x.finding.severity).sort((a, b) => ["info", "low", "medium", "high", "critical"].indexOf(b) - ["info", "low", "medium", "high", "critical"].indexOf(a))[0] ?? "low";
        return { badge: list.length > 9 ? "9+" : String(list.length), tooltip: `RepoScope: ${list.length} Finding(s)`, color: new vscode.ThemeColor(SEVERITY_COLOR[worst]) };
      },
    }),
  );

  // Tree view
  const tree = new OverviewTree(state);
  context.subscriptions.push(vscode.window.registerTreeDataProvider("reposcope.overview", tree));

  state.changed.event(() => {
    updateAll();
    lensChanged.fire();
    decoChanged.fire(undefined);
    tree.refresh();
  });
  context.subscriptions.push(
    vscode.workspace.onDidOpenTextDocument((d) => void updateDocument(d)),
    vscode.workspace.onDidSaveTextDocument((d) => void updateDocument(d)),
    vscode.window.onDidChangeVisibleTextEditors(() => updateAll()),
    vscode.workspace.onDidChangeConfiguration((e) => e.affectsConfiguration("reposcope") && void state.refresh()),
  );

  // Commands
  context.subscriptions.push(
    vscode.commands.registerCommand("reposcope.refresh", () => state.refresh()),
    vscode.commands.registerCommand("reposcope.setToken", async () => {
      const token = await vscode.window.showInputBox({ prompt: "RepoScope API-Token (leer = entfernen)", password: true, ignoreFocusOut: true });
      if (token === undefined) return;
      if (token) await context.secrets.store(TOKEN_KEY, token);
      else await context.secrets.delete(TOKEN_KEY);
      await state.refresh();
    }),
    vscode.commands.registerCommand("reposcope.openReport", async () => {
      const url = state.reportUrl();
      if (url) await vscode.env.openExternal(vscode.Uri.parse(url));
      else void vscode.window.showInformationMessage("RepoScope: keine Analyse geladen.");
    }),
    vscode.commands.registerCommand("reposcope.showFinding", async (fingerprint?: string) => {
      const findings = state.visibleFindings();
      let finding = findings.find((f) => f.fingerprint === fingerprint);
      if (!finding) {
        const pick = await vscode.window.showQuickPick(
          findings.map((f) => ({ label: `${f.rank ? `#${f.rank} ` : ""}${f.title}`, description: f.ruleId, detail: f.spans[0] ? `${f.spans[0].path}:${f.spans[0].startLine}` : undefined, f })),
          { placeHolder: "Finding wählen" },
        );
        finding = pick?.f;
      }
      const span = finding?.spans[0];
      if (!finding || !span || !state.session) return;
      const doc = await vscode.workspace.openTextDocument(vscode.Uri.file(path.join(state.session.root, span.path)));
      const placed = (await state.placedFor(doc)).find((p) => p.finding.fingerprint === finding?.fingerprint);
      const editor = await vscode.window.showTextDocument(doc);
      const range = placed?.range ?? new vscode.Range(span.startLine - 1, 0, span.startLine - 1, 0);
      editor.selection = new vscode.Selection(range.start, range.start);
      editor.revealRange(range, vscode.TextEditorRevealType.InCenter);
      if (placed?.stale) void vscode.window.showInformationMessage("RepoScope: Die Stelle hat sich seit der Analyse geändert (veraltet).");
    }),
    vscode.commands.registerCommand("reposcope.analyzeHead", async () => {
      const s = state.session;
      if (!s?.projectId || !s.repoKey || !s.headSha) {
        void vscode.window.showInformationMessage("RepoScope: Projekt oder HEAD nicht gefunden.");
        return;
      }
      const api = await state.api();
      const out = await api.post<{ jobIds: string[]; analysisIds: string[] }>(`/projects/${s.projectId}/analyses`, { repoKey: s.repoKey, sha: s.headSha });
      const job = out.jobIds[0];
      await vscode.window.withProgress({ location: vscode.ProgressLocation.Notification, title: "RepoScope analysiert HEAD …", cancellable: false }, async () => {
        for (let i = 0; job && i < 900; i += 1) {
          const status = await api.get<{ status: string }>(`/jobs/${job}`);
          if (["succeeded", "failed", "cancelled", "deduplicated"].includes(status.status)) break;
          await new Promise((r) => setTimeout(r, 2000));
        }
      });
      await state.refresh();
    }),
  );

  void state.refresh();
}

class OverviewTree implements vscode.TreeDataProvider<vscode.TreeItem> {
  private readonly emitter = new vscode.EventEmitter<void>();
  readonly onDidChangeTreeData = this.emitter.event;

  constructor(private readonly state: State) {}

  refresh(): void {
    this.emitter.fire();
  }

  getTreeItem(item: vscode.TreeItem): vscode.TreeItem {
    return item;
  }

  getChildren(item?: vscode.TreeItem): vscode.TreeItem[] {
    const s = this.state.session;
    if (!s) return [new vscode.TreeItem("No analysis loaded – run “RepoMonitor: Refresh”")];
    if (!item) {
      const grade = new vscode.TreeItem(s.overview ? `Score ${s.overview.score === null ? "–" : Math.round(s.overview.score)} / 100` : (s.projectName ?? "RepoMonitor"));
      grade.description = s.exactMatch ? "HEAD analysed" : s.analyzedSha ? `analysis ${s.analyzedSha.slice(0, 8)}` : s.offline ? "offline" : "";
      grade.tooltip = s.overview?.summary;
      grade.command = { command: "reposcope.openReport", title: "Open report" };
      return [grade, section("Top actions", "plan"), section("Most relevant findings", "fix"), section("Change hotspots", "hotspots")];
    }
    if (item.contextValue === "fix") {
      return this.state
        .visibleFindings()
        .filter((f) => f.rank !== null)
        .sort((a, b) => (a.rank ?? 0) - (b.rank ?? 0))
        .slice(0, 5)
        .map((f) => {
          const t = new vscode.TreeItem(`#${f.rank} ${f.title}`);
          t.description = f.ruleId;
          t.command = { command: "reposcope.showFinding", title: "Show", arguments: [f.fingerprint] };
          return t;
        });
    }
    if (item.contextValue === "hotspots") {
      return s.hotspots.map((h) => {
        const t = new vscode.TreeItem(h.path.split("/").slice(-1)[0] ?? h.path);
        t.description = `${h.score} changes`;
        t.tooltip = h.path;
        t.command = { command: "vscode.open", title: "Open", arguments: [vscode.Uri.file(path.join(s.root, h.path))] };
        return t;
      });
    }
    if (item.contextValue === "plan") {
      return s.actions.map((m, i) => {
        const t = new vscode.TreeItem(`${i + 1}. ${m.title}`);
        t.description = `${m.findings} finding${m.findings === 1 ? "" : "s"}${m.effort ? ` · effort ${m.effort}` : ""}`;
        return t;
      });
    }
    return [];
  }
}

function section(label: string, id: string): vscode.TreeItem {
  const t = new vscode.TreeItem(label, vscode.TreeItemCollapsibleState.Expanded);
  t.contextValue = id;
  return t;
}

export function deactivate(): void {}
