# NixOS configuration

This flake automatically discovers named hosts with `hosts/<name>/configuration.nix`; current names are `personal-laptop` and `personal-desktop`. The base installer is `packages.x86_64-linux.base-iso`. Host names organize configurations; they do not provide credentials or policy isolation. Impermanence remains **disabled**. The audit and Stage-one validation notes below are historical snapshots, not claims of current multi-host installer validation.

## Installation and current status

See [INSTALLATION.md](INSTALLATION.md) for the host model, installer instructions, and scope limits. For the complete laptop-to-USB-to-desktop checklist, see [Replace Windows on the desktop: step-by-step](INSTALLATION.md#replace-windows-on-the-desktop-step-by-step). A separate smaller, command-line-only installer is available as `packages.x86_64-linux.minimal-iso`; see [Smaller command-line installer ISO](INSTALLATION.md#smaller-command-line-installer-iso) for its build and live-session guidance. The smaller ISO has been built and passed UEFI console-boot and existing/new-host dry-run checks; see [minimal installer validation](MINIMAL-INSTALLER-TEST.md). A full installation from this image has not been rerun, and the graphical ISO measurements below do not establish its memory or download requirements.

### Latest measured installation test — December 29, 2026

See the [full installation test report](INSTALLATION-TEST-REPORT.md). The latest measured ISO has SHA-256 `d6f1ebab1a2d243f5c4019f987f910ef2a8d8478afbbdab079830efb35d974a3`; an exact `personal-desktop` full VM installation succeeded in **6m55s**, using **7.330 GiB**. Physical hardware and Secure Boot remain unverified.

### Earlier validation results

- The base ISO built; 62 installer tests and 31 NixOS MCP tests passed.
- A fresh 48 GiB virtual disk completed an online install of new desktop-role host `test-workstation`: target build completed before the wipe, encrypted installation succeeded, and the installed system booted through its EFI loader.
- The initial live-session test booted the extracted kernel/initrd directly via UEFI with diagnostic serial output. The installed EFI boot used the real loader with a temporary serial option.
- The end-to-end install test was run on the preceding documentation-only revision. Comparison confirmed the installer implementation, runtime wrapper, and embedded configuration were the same; only `INSTALLATION.md` differed.
- Earlier ISO artifact (superseded by the measured rebuild above): `/home/kettroni/nixos/result-base/iso/nixos-25.11.20251117.89c2b23-x86_64-linux.iso` (2,919,235,584 bytes; SHA-256 `fd76ab480a6e8e178cd494d1beb6d5d931ada293580397bd54638d280c69ae5c`).
- Dry-run selection passed for existing `personal-desktop` and a new host. An incorrect `BUILD` confirmation was refused with the disk left blank.
- Post-install checks passed for login and sudo; the password-hash file had owner UID 0 and mode 0600; detected hardware was saved; the local Git repository had no remotes; and the host-specific alias, Home Manager oneshot, and display manager checks passed with no failed units.

### Remaining limits

- The final documentation-only rebuilt ISO completed a normal UEFI graphical smoke test: graphical boot and **Super+Enter** were observed. The smoke test used no internal disk and no network.
- Existing-host preparation was evaluated, including the `personal-laptop` forced storage override; this was not a full existing `personal-laptop` reinstall. Physical hardware and Secure Boot remain unverified.
- No pinned input revisions or `narHash` values changed; only malformed KMonad URL metadata was corrected. No activation on the existing machine, physical disk writes, or personal-data migration occurred.

[DESKTOP-TRIAL.md](DESKTOP-TRIAL.md) is a superseded pointer to the historical desktop-specific ISO trial; it is not the current installation workflow.

## Sources of truth

- Use `/home/kettroni/nixos` as the working checkout for the laptop. Both the `sw` shell alias and Qtile's `M-s` shortcut target this checkout and the `personal-laptop` output through `nixos-config-mcp`.
- `flake.nix` declares inputs; `flake.lock` pins their revisions. Keep intentional lock changes under version control.
- `hosts/personal-laptop/hardware-configuration.nix` carries the `nixos-generate-config` generation marker. It declares detected hardware, filesystem UUIDs and swap, not a reproducible partition-creation procedure.
- `hosts/personal-laptop/configuration.nix` contains laptop-specific policy. `modules/base.nix` contains shared system policy and the Home Manager integration.
- `home/` contains user configuration and repository-sourced Emacs and Qtile files. Custom configuration can be just as declarative as generated configuration.
- Keep both NixOS and Home Manager `stateVersion` at `24.05` during this migration. These values are compatibility settings, not the current package release.

The user confirmed that `/etc/nixos` is the original, superseded checkout. The active source of truth is `/home/kettroni/nixos`, moved into the home directory so routine source edits do not require `sudo`. The old checkout has different flake and lock files, but is not an actively maintained alternative. It has not been moved or removed; retaining it as a historical reference is optional.

## Applying changes

The packaged `nixos-config-mcp --root /home/kettroni/nixos --host personal-laptop switch` command validates before requesting typed confirmation and OS authorization. It needs an interactive terminal. See `tools/nixos-mcp/README.md` for first-activation/bootstrap instructions and approval boundaries.

Reload an existing shell after activating alias changes and reload Qtile's configuration after activating shortcut changes. Edit source files as your normal user; administrative privileges are for activation, not routine edits to this checkout.

## ECA settings

`home/eca-settings.nix` and `home/eca.nix` manage the global ECA configuration for both `personal-laptop` and `personal-desktop`, including the existing orchestrator and worker models and prompts. The repository MCP launcher targets the host configured when Nix evaluates the system; it does not select a host from ECA's runtime environment. The Lisp MCP is laptop-only and uses an external checkout that is not deployed by this repository.

Credentials and authentication remain local; do not put secrets in Git or the Nix store. After activating with `sw`, restart ECA or start a new chat to load the generated configuration. Edit the source Nix files, not the generated configuration link.

On an existing system, if `~/.config/eca/config.json` is an unmanaged regular file, move it aside to a private, non-existing backup path before the first `sw`; do not overwrite an existing backup. No move is needed if the file is absent. The generated configuration is managed by Home Manager; this setup does not configure forced overwrites or backups for that existing file.

To deploy changes to the other computer, commit and push these repository changes from the source machine, then pull on the other computer and run `sw`. Preserve generated desktop hardware configuration files and resolve any repository divergence before deployment. This workflow does not assume the installed checkout already has a remote or shared history.

## Audit snapshot (historical laptop snapshot)

The observations below come from the earlier laptop audit and are historical, not current validation of the desktop workflow or guarantees about every file or service:

| Area | Finding | Follow-up |
| --- | --- | --- |
| Host separation | Historical finding: at that audit, both host outputs evaluated to the same system and desktop imported laptop hardware. This is superseded by the current desktop configuration, which has separate installed-system policy and a generic `hosts/personal-desktop/hardware-configuration.nix`. | The separate generic module is not detected target hardware; confirm actual hardware support before relying on it. |
| Storage | `/dev/sda1` is ext4 and contains `/`, `/nix`, and `/home`; `/boot` is a separate vfat filesystem, with separate swap. Root and boot UUIDs match the laptop hardware module. | Design persistent mounts before changing root. No formatting is planned. |
| Hardware | Approximately 8 GB RAM; roughly 104 GiB used on root at audit time. | Size backups from fresh measurements; bound tmpfs usage and keep large data off ephemeral root. |
| Packages | The user profile lists `devenv-1.10` and `home-manager-path`. `devenv` is not in the inspected system/home package lists. | Decide whether devenv belongs in Home Manager or project environments, then migrate and verify before removing its profile entry. Do not remove `home-manager-path` as presumed residue. |
| Credentials | The account is declared but no password/hash-file provisioning is declared in the inspected configuration. | Establish secure persistent credential provisioning and a tested recovery login before any root reset. |
| User configuration | Live Bash, Qtile and Emacs files inspected are Home Manager links into `/nix/store`. | Preserve repository sources; do not persist their generated links as hand-maintained configuration. |
| Mutable user state | SSH data, keyrings, Chromium data, direnv state and ECA configuration are present. Contents were not inspected. | Classify data versus regenerable state and secrets. Back up required data without committing secrets. |
| System state | NetworkManager and Bluetooth are enabled; their state directories exist. OpenSSH is enabled. | Preserve required connections, pairings and host identity. |
| KMonad | NixOS manages a service, while Emacs has separate process-kill/manual-start commands. | Consolidate normal service control and separate temporary configuration testing; not changed yet. |
| Old application state | Additional application and display-manager directories exist. | Directory presence does not prove a package is installed or a service is active. Inspect before deleting. |
| Recovery | No backup restore or impermanent boot has been tested by this audit. | Treat both as migration blockers. |

The audit did not read private keys, passwords, tokens or connection secrets. It did not enumerate all user data, root profiles, runtime overrides, development tool downloads, or firmware settings. A clean Git tree alone does not establish a fully reproducible machine.

## Staged impermanence migration: no reinstall

Impermanence manages persistence mappings; the root-reset mechanism and persistent backing mounts must be designed separately. Merely adding `/persist` on today's root does not make root ephemeral.

### Stage 1: configuration cleanup

- [x] Route Qtile's rebuild shortcut to the existing interactive laptop switch workflow rather than the nonexistent `default` output.
- [x] Remove unnecessary `sudo` from source-editing aliases.
- [x] Record the audit and migration gates here.
- [x] Confirm the authoritative checkout: `/home/kettroni/nixos`; `/etc/nixos` is the superseded original.
- [ ] Document a fresh-install/restore procedure using the authoritative checkout.
- [ ] Move intentionally retained profile-installed tools into appropriate declarations.
- [ ] Inventory external executables, development environments, mutable application configuration and runtime service overrides.
- [ ] Decide whether SSH and graphical autologin are intended laptop policy; review rather than silently changing them.

### Stage 2: backup, credentials and persistence inventory

- [ ] Make an external backup of irreplaceable data, configuration history and required secrets; test restoring representative files.
- [ ] Ensure recovery media and a recovery login work. A bootloader generation alone is not a verified storage-migration rollback.
- [ ] Choose secure password provisioning, such as a persistent root-readable hash file outside the Nix store. Never commit password material or private keys.
- [ ] Preserve the full home directory initially, including `/home/kettroni/projects` (ordinary projects) and `/home/kettroni/nixos` (the separate system configuration checkout). Selective home impermanence is a later, separate migration.
- [ ] Review candidate system persistence: `/etc/machine-id`, SSH host key files, `/var/lib/NetworkManager`, `/etc/NetworkManager/system-connections`, `/var/lib/bluetooth`, `/var/lib/nixos`, and any required logs or additional service state. This is a checklist, not a final persistence declaration.
- [ ] Keep `/nix`, including its database and profiles, on persistent storage. Decide explicitly how swap and hibernation should work.

### Stage 3: design and test root impermanence

A candidate no-formatting approach is to mount the existing ext4 root as persistent backing storage, expose its existing `/nix` and `/home` at their usual paths, and use tmpfs for the new root. This is a design option, not an instruction to switch mounts now. Btrfs conversion is not a prerequisite.

- [ ] Validate the existing filesystem layout, mount dependencies, available memory and initrd behavior for the chosen approach.
- [ ] Add and lock the impermanence input, import its NixOS module for the laptop only, and declare reviewed persistence mappings.
- [ ] Mark required persistent/ephemeral boot mounts appropriately with `neededForBoot`; avoid mounting a new empty home over existing data or creating overlapping persistence definitions.
- [ ] Migrate and verify permissions/ownership of persistent state while the original installation remains recoverable.
- [ ] Build and review the complete configuration without activation; test the mount/persistence design in a disposable environment first.
- [ ] Plan an attended reboot with external recovery available. Do not add a root-wiping script or format partitions as part of routine cleanup.
- [ ] After boot, verify login and sudo, networking, Bluetooth, stable machine/SSH identity, Home Manager, and persistence across a second reboot.
- [ ] Verify a deliberately created disposable root file disappears while designated persistent data survives.

### Stage 4: optional selective home persistence

See [PERSISTENCE.md](PERSISTENCE.md) for the metadata-based inventory of this laptop's user configuration, credentials, application state and caches. It is a planning document, not an enabled persistence manifest.

The user keeps ordinary projects in `/home/kettroni/projects`; the system configuration checkout is separately located at `/home/kettroni/nixos`. If home persistence becomes selective, preserve both directories in full, including local Git history, uncommitted changes, untracked files and non-Git project data. Re-cloning repositories is not a substitute for preserving this work.

Only after root impermanence is stable, classify documents/projects, browser state, SSH material, keyrings, application configuration and caches. Keep configuration reproducible where practical; preserve data and secrets explicitly. Avoid blanket persistence of `.config`, `.cache`, or `.local/share` merely to make errors disappear. Impermanence is not a substitute for backups.

## Stage-one validation (historical snapshot)

The checks below record an earlier laptop-focused stage; they are not current desktop validation.

- Python AST parsing and exact rebuild-shortcut command checks passed.
- Offline Nix evaluation of both host toplevel derivation paths passed without changing the lock file. This is evaluation, not a system build or boot test.
- Git whitespace checks passed; editor diagnostics reported no diagnostics for the changed Nix and Python files.
- Evaluation warned that the extra binary cache/key settings were ignored for the untrusted invoking user, and that a platform attribute is deprecated. These warnings remain to be reviewed.
- Emacs package discovery reported `auto-recompile`, `kbd-mode` and `mkprj` as not found in the package set; matching local `.el` files exist under `home/emacs/elisp`. Actual editor behavior was not tested.
- No system activation, input update, profile removal, disk modification or credential change was performed.

## Upstream references

- `nix-community/impermanence`, upstream `README.org`: root-reset prerequisites, persistent files/directories and early-boot mount requirements.
- `NixOS/nixpkgs`, `nixos/modules/misc/version.nix`: `system.stateVersion` compatibility semantics.

Check documentation against the revisions actually pinned when implementing Stage 3.
