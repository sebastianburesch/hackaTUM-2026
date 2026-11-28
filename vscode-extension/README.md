# RepoScope für VS Code (EX-04)

Zeigt die kritischen Stellen der lokalen Codebasis aus RepoScope-Analysen. Liest nur Analyse-Ergebnisse; lokal
werden ausschließlich Git-Lesebefehle ausgeführt (`rev-parse`, `remote get-url`, `diff`, `merge-base --is-ancestor`,
`cat-file -e`).

```bash
cd vscode-extension
npm ci
npm run build      # dist/extension.js (esbuild)
npm test           # Zeilen-Remapping, Remote-Normalisierung, Offline-Import
npm run package    # .vsix (vsce)
```

Einstellungen: `reposcope.serverUrl`, `reposcope.showCodeLens`, `reposcope.minSeverity`, `reposcope.source`
(`server` oder Pfad zu `findings.json`/SARIF). Token: Befehl „RepoScope: API-Token setzen“ (SecretStorage).
