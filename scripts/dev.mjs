// SPDX-License-Identifier: AGPL-3.0-or-later
// `npm run dev`: start the backend and the desktop app side by side. Ctrl+C stops both,
// because the terminal sends the interrupt to the whole process group on macOS and Windows.
import { spawn } from "node:child_process";

for (const script of ["backend", "desktop"]) {
  spawn("npm", ["run", script], { stdio: "inherit", shell: true });
}
