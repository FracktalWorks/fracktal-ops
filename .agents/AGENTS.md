# Project Rules — Fracktal OPS

## UI & Design System Guidelines
1. **Design System:** Strictly adhere to `apps/frontend/DESIGN_SYSTEM.md` and the `fracktal-design-system` skill.
2. **Colors:** Use `#f25e50` for Fracktal Red primary accent, `#ffffff` light canvas, `#3c3c3c` ink body text, `#111111` dark bands, and `#e6e6e6` hairline borders.
3. **Typography:** Use `Montserrat` for UI/Body text and `JetBrains Mono` for code/dimensions/G-code technical data.
4. **Border Radius:** Enforce 6px border-radius (`rounded-md` / `--radius: 0.375rem`) for cards, dialogs, inputs, and buttons.
5. **Tone:** Direct, confident, engineering-focused tone. Avoid marketing hype keywords (*cutting-edge*, *revolutionary*, *ecosystem*, *seamless*, *leveraging*).

## Git Workflow & Branching Guidelines
1. **Strict GitHub PR Policy:** NEVER run `git push origin main` or push directly to `main`/`master`.
2. **Feature Branches:** All changes, fixes, and features must be committed to local feature/fix branches (e.g. `feat/...` or `fix/...`).
3. **No Unrequested Pushes:** STRICT RULE: NEVER run `git push` (to any remote or branch) UNTIL the user explicitly tells or asks you to push the code. Keep all work local until instructed to push.

## Storage & Disk Usage Guidelines
1. **STRICT E: Drive Only Policy:** NEVER download, write, or install anything on the `C:` drive.
2. **Workspace & Temp Storage:** ALL temporary files, caches (`PIP_CACHE_DIR`, `UV_CACHE_DIR`, `NPM_CONFIG_CACHE`), build artifacts, Python virtual environments (`.venv`), node modules, uploaded files, and logs MUST strictly reside on the `E:` drive (`Work (E:)`).


