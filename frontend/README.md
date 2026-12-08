# Frontend

React, TypeScript, Vite and Konva UI for this repo. What the tools do is in the [root README](../README.md).

```powershell
cd frontend
npm ci
npm run build    # tsc -b && vite build, output in dist/
npx oxlint src
```

From the repo root, `.\run.ps1 dev` starts Vite and the API. `.\run.ps1 build` runs the same production build.

Routes are registered in [src/App.tsx](src/App.tsx). Request and response types in [src/api.ts](src/api.ts) must stay in step with `backend/app/models.py`.
