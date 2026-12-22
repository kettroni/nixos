# NixOS configuration MCP controller

This package provides an MCP server for the fixed repository `/home/kettroni/nixos` and an explicitly selected named flake host, such as `personal-laptop` or `personal-desktop`. The project ECA configuration selects the `personal-laptop` host. Its ten tools are:

- `config_list`, `config_read`, `config_search`: inspect repository text files.
- `config_edit`, `config_create`: make allowlisted configuration edits in `flake.nix`, `flake.lock`, and the `home/`, `hosts/`, `modules/`, and `installer/` trees.
- `config_diff`: report the Git diff and untracked file names without staging.
- `config_update`: explicitly update named flake inputs.
- `config_validate`: snapshot and validate/build the selected host without activation.
- `job_status`: poll a background job and retrieve its log/result.
- `config_switch`: activate a system only from a successful validation receipt.

## Normal workflow

1. Inspect and edit configuration, then review `config_diff`.
2. Call `config_validate` and poll its job with `job_status`. Validation snapshots tracked and non-ignored untracked files, runs `nix flake check`, and builds only the selected host's `config.system.build.toplevel`. It does not activate the system.
3. Review the successful validation receipt (`source_digest`, `system`, and `host`), then request `config_switch` with its validation ID. The project ECA config asks for approval of this tool. Poll the returned job using `job_status` and inspect the activation receipt.

Edits invalidate outstanding receipts. Jobs and receipts live only in the server process and are lost on restart. Job log offsets are byte offsets, not character offsets. The runtime closes gracefully by waiting for active jobs before cleaning up its private logs and snapshots. Validation builds use temporary output links so that the built system remains referenced while the process is alive; a restarted server does not retain those references. Server snapshots include tracked and non-ignored untracked files. Ordinary Git-based flakes exclude new untracked files until they are staged with `git add`; by contrast, the documented `path:/home/kettroni/nixos` bootstrap reads the working-tree source, including unstaged source files. This server does not stage files automatically.

## Bootstrap and CLI

When the package is not yet available through Home Manager, bootstrap it with:

```sh
nix run --no-update-lock-file --no-write-lock-file path:/home/kettroni/nixos#nixos-config-mcp -- --root /home/kettroni/nixos --host personal-laptop switch
```

The `switch` command validates first, displays the resulting information, asks for the exact typed confirmation `switch personal-laptop`, and then requests operating-system authorization. The configured `sw` shell alias uses the packaged command with the `personal-laptop` host. After the first activation, an already-running shell still has its old alias definition; start a new shell to load the updated alias. Until then, use this documented bootstrap command or ECA for first activation. The Qtile `M-s` shortcut opens Alacritty and runs the same packaged `personal-laptop` switch command, including validation, typed confirmation, and OS authorization. An existing Qtile session must reload its configuration after activation to pick up the shortcut change.

After changing server/package code or `.eca/config.json`, reload or reconnect the MCP server in ECA. After packaging checks, reconnect/reload the MCP server before relying on the updated package. ECA trust mode or remembered approvals can bypass per-call approval prompts; keep those disabled and approve once when the ECA approval gate is intended. Generic shell/editor tools and manually running `nixos-rebuild` are outside this gate.

## Authorization and limitations

Activation invokes the NixOS wrapper at `/run/wrappers/bin/pkexec` by absolute path; it is not found through the package's `PATH`. It requires polkit to be enabled (`security.polkit.enable`) and a working session authentication agent. This repository does not explicitly set `security.polkit.enable`, so the running system may rely on defaults. Authentication can fail when the server is running over stdio without an available agent. If so, fix the OS authentication/agent setup outside this server; do not bypass authentication or add a passwordless privilege rule.

This is not a sandbox against malicious Nix code: a user-authorized activation runs arbitrary configuration as root. Validation is not a security proof of the configuration. Builds are not runtime or hardware tests. The `test` command is not used by the controller because it activates rather than merely validates. The desktop configuration removes its obsolete window-manager `backend` option; select the Wayland Qtile session at login if needed. Desktop activation remains unsafe until its configuration imports suitable desktop hardware rather than the laptop hardware configuration. If activation partially fails, the system profile may already have changed; the helper reports this and does not auto-rollback. Manual recovery may be required.

Snapshots are placed in the Nix store during evaluation/build, so do not put secrets in repository files. Repository exclusions are honored, but any included tracked or untracked file may be copied into a snapshot.
