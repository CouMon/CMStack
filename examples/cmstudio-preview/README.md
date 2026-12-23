# CMStudio local preview

This isolated workspace is the live Vue application used by the CMStudio
development workbench. It has no production server and does not change
`apps/reference`. The Vite development plugin exposes the workbench only on
loopback and limits source writes to `web/src/pages`.

The local sample specification contains synthetic, approved design tokens to
exercise guarded token edits. It is not a formal visual approval. CMStudio
continues to report visual approval as `UNVERIFIED`.

From the repository root, start the Owner preview in a hidden background
process with:

```powershell
.\.venv\Scripts\python.exe tools\p2c_cmstudio_preview.py
```

Open `http://127.0.0.1:8313/__cmstudio/`. The workbench edits the real
`web/src/pages/StudioDemo.vue` file and displays the Editor Engine's diff
before applying any change. Vite HMR updates the embedded application.

Stop this preview while preserving its source history with:

```powershell
.\.venv\Scripts\python.exe tools\p2c_cmstudio_preview_stop.py
```

The workbench's source snapshots, lock records, logs, screenshots, and
run receipts are stored under `reports/p2c-cmstudio/runtime/`.
