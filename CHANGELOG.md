# Changelog

## 1.2.0

- Resolve the server path from the package itself. A new `jev-paths` Host plugin
  publishes `{ packageDir, serverPath, python }` via `ctx.provide('jevPaths')`, and
  the `jev-mcp` row injects it and reads the values with `!!js`. The patch no longer
  names `/home/<user>/…`, so the same bundle works from a linked checkout or a
  packed install on another machine.
- Add the MIT license.
- Ship `index.js`, and keep `server/`, `bin/`, `CHANGELOG.md` and `LICENSE` in the
  package `files` list.

## 1.1.0

- Consolidate into one package: the MCP server and shared client move to `server/`,
  the CLI to `bin/`, and the bundle patch points at the in-repo server. `~/.local/bin/jev`
  becomes a symlink to `bin/jev`.

## 1.0.1

- Rename the tools to `mcp__jev__decide`, `mcp__jev__usage` and `mcp__jev__models`;
  the old ids repeated the namespace (`mcp__jev__jev_decide`). Locale metadata follows.

## 1.0.0

First release.

- Three MCP tools over an OpenCode Go subscription: `decide`, `usage`, `models`.
- `jev` CLI over the same client: `ask`, `run`, `usage`, `models`, `selftest`.
- Plugin-card metadata in seven locales, with icon and detail image.
- The `jev-mcp` row mounts at profile root, so every agent preset gets the tools.
