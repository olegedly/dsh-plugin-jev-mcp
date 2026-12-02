/**
 * Publishes this package's own location so the MCP client row can spawn the
 * server that ships beside it, instead of naming a path that only exists on the
 * machine it was written on.
 *
 * Why a service rather than the path inline: a bundle may be installed as a
 * linked checkout or as a packed copy, and `import.meta.url` is the only thing
 * that is correct in both. The patch's `jev-mcp` row declares `inject: [jevPaths]`
 * and reads `ctx.get('jevPaths')`, so the loader evaluates its config only after
 * this service exists.
 *
 * This plugin deliberately imports nothing from DSH: a linked bundle resolves
 * modules from its checkout, where DSH packages are not installed.
 */
import { existsSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

export const name = 'jev-paths';

/** No services needed; only the loader context. */
export const inject = [];

export function apply(ctx) {
  const packageDir = dirname(fileURLToPath(import.meta.url));
  const serverPath = join(packageDir, 'server', 'jev_mcp.py');
  const python = process.env.JEV_PYTHON ?? (process.platform === 'win32' ? 'python' : 'python3');

  if (!existsSync(serverPath)) {
    ctx.logger?.warn?.(
      'jev-paths: %s is missing; the jev MCP server cannot start. Reinstall the bundle with its server/ directory.',
      serverPath,
    );
  }

  ctx.provide('jevPaths', { packageDir, serverPath, python });
}
