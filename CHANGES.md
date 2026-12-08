# AI Warehouse — working rules

- **UI work:** read and follow [`DESIGN.md`](DESIGN.md) (identity, tokens, RTL, motion, permissions, glossary, definition of done).
  Keep new UI consistent with it, and update it in the same change when the identity evolves.
- Analyse before changing. Don't change logic or behaviour unless the task asks for it. Keep code compact, separated and working.
- Frontend: Nuxt 4 + Vue 3, with **bun** as the package manager (`bun install`, `bun run build`). Backend: FastAPI and PostgreSQL (`backend/`).
- Always test:
  - **Frontend:** run `bun run build` (type check), then check the page in Arabic and English.
  - **Backend:** run `pytest` in `backend/` against PostgreSQL.
- Role-based navigation lives in `app/utils/access.ts`. The backend enforces every permission.
- Backend hot paths live in `backend/app/speedups/` (Cython). The `.py` file is the source of truth and the `.pxd` adds C types.
  After editing one, rebuild it (`python setup_speedups.py build_ext --inplace`) and run `tests/test_speedups.py`.
