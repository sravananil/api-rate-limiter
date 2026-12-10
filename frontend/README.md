# RateGuard Dashboard

The dashboard is a React and TypeScript application built with Vite. Its API
client reads `VITE_API_BASE_URL`; for local development, copy `.env.example` to
`.env.local` and set the URL of the FastAPI backend. Do not put credentials or
administrator tokens in Vite environment variables because they are bundled
into browser assets.

From this directory:

```powershell
npm ci
npm run dev
npm test
npm run build
```

The production Docker image serves the Vite build using Nginx. The root
[README](../README.md) documents the full Compose setup and backend workflows.
