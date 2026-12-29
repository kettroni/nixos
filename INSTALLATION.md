# Build and install NixOS hosts

> **Status:** The base installer ISO has been built, and 62 mocked installer tests and 31 NixOS MCP tests passed. These results are not an end-to-end installation test or a physical-hardware test. See the repository README and current build report for recorded end-to-end validation outcomes; do not infer them from the historical single-host desktop ISO trial. Physical hardware compatibility and Secure Boot remain unverified. This documentation makes no blanket readiness claim.

## Host model

The flake discovers host configurations automatically under `hosts/<name>/configuration.nix`. The current host names are `personal-laptop` and `personal-desktop`; names are labels, not credentials or policy-isolation boundaries. `modules/base.nix`, `workstation.nix`, `laptop.nix`, `host-identity.nix`, and `installer-storage.nix` provide shared base, workstation, laptop, identity, and encrypted installer-storage roles. The existing laptop configuration retains its hardware-specific filesystem UUIDs and KMonad device path. A newly generated host gets detected hardware configuration rather than a fixed device identity.

`host-identity` sets the configured hostname when that host's system is built and activated. Editing or selecting a host does not change the hostname of the currently running system immediately; it takes effect only after a rebuild and activation.

The host templates currently share the `kettroni` account and personal application configuration. A host name does not infer an organization, work policy, credentials, or isolation. Review and deliberately add any work-specific configuration in modules; do not assume organization policy is supplied automatically.

## Build the base installer ISO

From the source checkout, build the ISO with:

```sh
nix build --no-update-lock-file --no-write-lock-file 'path:/home/kettroni/nixos#base-iso' --out-link result-base --max-jobs 1 --cores 2
```

The command uses the checked-in lock file without updating it. The base live session uses Qtile; **Super+Enter** opens a terminal. Connect to the network with `nmtui` before installation. First run `sudo install-host --dry-run`: this read-only preview selects a host and disk but does not prepare or build the target system, and any minimum disk-size indication is provisional.

## Smaller command-line installer ISO

The separate `minimal-iso` output is designed to reduce live-image size by using the pinned NixOS minimal installation-CD profile and xz SquashFS compression. It does not import the workstation profile or Home Manager into the live system. It embeds the installer and the filtered configuration source; selecting the existing `personal-desktop` host or creating a new host with the `desktop` role still builds the normal full installed desktop system. The existing `base-iso` output and its `result-base` link remain separate and unchanged.

Build it from the source checkout with the checked-in lock file:

```sh
nix build --no-update-lock-file --no-write-lock-file 'path:/home/kettroni/nixos#minimal-iso' --out-link result-minimal --max-jobs 1 --cores 2
```

List the actual image filename produced by this build rather than assuming it matches the base image:

```sh
find result-minimal/iso -maxdepth 1 -type f -name '*.iso' -printf '%f\n'
```

Use the filename printed there for subsequent copy and verification commands. This smaller ISO boots to a Finnish-layout text console and automatically logs in locally as `kettroni`; local sudo is passwordless, while root and `nixos` logins are locked and SSH is off. There is no live Qtile session or **Super+Enter** terminal shortcut. Read the guide with `less /etc/installation.md`, connect with `nmtui`, run `sudo install-host --dry-run`, and start `sudo install-host` only when ready. Internet access is required for the pre-erase target preparation/build; this is not an offline installer.

The writable live Nix-store overlay has a tmpfs size limit of `90%`. This is a RAM-backed upper bound, not reserved or supplied RAM; zram is enabled but does not add physical RAM. The exact target system is built in temporary space before disk erasure, so the build still needs substantial actually available memory and writable store space. Check `free -h` and `df -h /nix/store` in the live session. No numeric minimum is established here. If preparation or build fails before erasure, stop; do not proceed to the erase confirmations.

A smaller image does not repair a faulty USB drive. Before installing, verify that the downloaded/copied ISO is the intended build and compare its SHA-256 with a read-back hash of the written USB data using the actual new ISO size; do not reuse the old base ISO's size or hash. Stop if the source and read-back hashes do not match. Consult the README for this image’s current validation status; existing graphical ISO build, boot, and full-VM installation results do not validate this minimal image or its resource needs.

The desktop-specific steps below describe the graphical `base-iso` where they mention Qtile or **Super+Enter**. When using `minimal-iso`, use the text console and commands described above instead, and substitute the actual `result-minimal/iso/` filename in USB-writing commands. The backup, target-identification, confirmation, and erase warnings apply to both images.

## Replace Windows on the desktop: step-by-step

### Back up and prepare

The installer erases the whole selected desktop drive. Writing the installer USB is a separate operation that erases the USB device. Before either operation, back up the Windows files and recovery material you need—including BitLocker recovery material—to storage separate from the desktop drive and USB. Check that the backup is readable. Disconnect the backup and, preferably, any unrelated drives from the desktop before installing.

Prepare a spare USB drive of at least 8 GB. A wired keyboard and Ethernet connection are preferred for the desktop live session.

### Use the current base ISO

The existing ISO artifact is:

```text
/home/kettroni/nixos/result-base/iso/nixos-25.11.20251117.89c2b23-x86_64-linux.iso
```

`result-desktop` is superseded. No rebuild is needed to use the recorded artifact; the optional build instructions in [Build the base installer ISO](#build-the-base-installer-iso) are for rebuilding. An existing ISO is a snapshot and does not change when the checkout is edited. Changes to `/etc/installation.md` require rebuilding the ISO to appear in the live image. A rebuild may produce a different filename, size, or hash; the README's existing validation results do not automatically apply to a rebuilt image. Keep this guide accessible separately from the desktop being installed.

### Identify and write the USB on the laptop

On the **laptop**, run this before inserting the USB:

```sh
lsblk -o NAME,PATH,SIZE,MODEL,TRAN,TYPE,MOUNTPOINTS
```

Insert the spare USB and run the same command again. Identify the newly appearing whole device by its model, size, and transport. Stop if you cannot identify it confidently. The output must identify the USB device, not a partition; never select the laptop's internal disk.

Unmount each mounted partition on the USB. For example, `sdX1` below is a placeholder for an actual verified USB partition; do not run it unchanged:

```sh
sudo umount /dev/sdX1
```

Write the ISO to the **whole USB device**, not a partition. Replace `/dev/sdX` with the verified whole-device path for the USB; the command overwrites that USB device:

```sh
sudo dd if=/home/kettroni/nixos/result-base/iso/nixos-25.11.20251117.89c2b23-x86_64-linux.iso of=/dev/sdX bs=4M status=progress conv=fsync
```

Wait for the command to finish successfully before removing the USB. If using a rebuilt ISO, substitute its actual filename rather than the recorded artifact path above.

### Boot and check the desktop without installing

Shut down Windows on the **desktop** and use its motherboard-specific boot-menu key to select the USB's UEFI boot entry. Legacy BIOS boot is unsupported. Secure Boot compatibility is unverified. If Secure Boot blocks booting, stop and review the desktop's firmware instructions. Do not assume the image is signed. Do not delete firmware keys or clear the TPM.

In the live session, **Super+Enter** opens a terminal. Connect to the network with `nmtui`; internet access is needed for the target build. If possible, check the desktop keyboard, mouse, display, network, and audio. List the desktop's disks with:

```sh
lsblk -o NAME,PATH,SIZE,MODEL,SERIAL,TRAN,TYPE,MOUNTPOINTS
```

Confirm which internal desktop drive is the intended target. Do not proceed if display, network, or disk detection is broken. Hardware compatibility is not guaranteed.

### Preview on desktop

Run:

```sh
sudo install-host --dry-run
```

Select the existing `personal-desktop` host, not `personal-laptop`, and check the target device path, model, serial number, and capacity. The preview does not build or write to disk; it prints the selection and exits automatically. Any minimum-size indication is provisional. The installer filters USB/removable targets, but do not rely on that alone: if the installer offers the installer USB as a target, stop.

### Install on desktop

Start the real flow on the **desktop**:

```sh
sudo install-host
```

Select `personal-desktop` and the verified internal desktop disk. Before online preparation and build, enter the literal confirmation `BUILD personal-desktop`. The build needs internet access and may need substantial live-system RAM and free Nix-store space. If preparation or build fails before erasure, the disk remains unchanged; stop and save the error rather than proceeding.

After the build and target recheck, verify the device again. Enter the exact displayed erase phrase for the actual device, in the form `ERASE /dev/...`, then enter exactly `I HAVE BACKED UP WHAT I NEED`. The selected desktop disk, including Windows and all other data on it, will be erased.

Enter the new `kettroni` login password twice; it must be at least 12 characters. Separately enter and verify the LUKS passphrase when prompted by `cryptsetup`. The documented early-boot layout is Finnish: check the live keyboard layout and do not assume symbols map the same way between layouts. Keep both credentials safe.

Wait for an explicit success report. If installation fails, stop and preserve the error instead of rerunning an erasure flow. For partition layout, security details, and the generic new-host variant, see [Guided install](#guided-install) below.

### Boot installed system and verify

Only after explicit success, shut down the **desktop**:

```sh
sudo poweroff
```

Wait for shutdown, remove the USB, and power on the desktop. Unlock LUKS with its passphrase, then log in as `kettroni` with the login password. Open a terminal with **Super+Enter** and check:

```sh
hostname
systemctl --failed
sudo -v
```

Expect hostname `personal-desktop`, no failed system services, and successful sudo authentication. Also check the desktop's network, audio, monitors, and applications. The installed configuration is at `/home/kettroni/nixos` on the desktop. Keep the backups and USB safely; do not rerun the installer for normal rebuilds.

## Guided install

Use the bundled ISO on a generic **x86_64 UEFI** machine. The installer does not support a legacy-BIOS install workflow. Follow this sequence:

1. Run `sudo install-host --dry-run` first. It previews host and disk selection only; it does not build the target or write to disk. Disk-size requirements shown before the build are provisional.
2. Start the real flow with `sudo install-host`. Select either an existing host configuration from the embedded source snapshot or **new host**. For a new host, enter a valid lower-case name of 1–63 characters, then choose the `laptop` or `desktop` role. Existing hosts do not prompt for a new role.
3. Select the target by checking its device path and displayed model, serial number, and capacity. This installer replaces the whole selected drive. It is not a dual-boot, partition-preserving, or keep-data mode; all contents, including Windows data, will be erased. Back up all required data and recovery material first. The installer does not make a backup.
4. Before the potentially costly online preparation/build, confirm exactly `BUILD <name>` for the selected host. The installer generates target hardware configuration and builds the exact target system in temporary space before any disk erase. This build requires internet access and may need substantial live-system RAM and free Nix-store space. It uses raw log output and closed stdin, pins inputs with `--no-update-lock-file`, ignores untrusted flake settings rather than auto-trusting them, and uses configured Nix cache defaults. It does not update pinned input revisions. A preparation/build failure before disk erasure leaves the target drive unmodified.
5. After a successful build and target recheck, verify the selected device again. Confirm the exact displayed erase phrase, `ERASE /dev/...`, then confirm exactly `I HAVE BACKED UP WHAT I NEED`. Do not continue if either the host or device is unclear.
6. Enter a new `kettroni` login password twice; it must be at least 12 characters. Separately enter and verify a LUKS passphrase when prompted by `cryptsetup`. Use a supported USB keyboard and the Finnish keyboard layout for early-boot unlock.
7. Wait for the installer to report success. Power off, remove the USB media, and boot from the installed disk. Unlock LUKS with its passphrase, then log in as `kettroni` with the local login password.

The installer creates GPT with a 1 GiB FAT32 EFI system partition and a LUKS2-encrypted ext4 root partition using the remainder of the drive. It configures no disk swap or hibernation; the workstation profile uses zram swap. The generated system is for x86_64 UEFI only. Physical hardware compatibility and Secure Boot support remain unverified.

When reinstalling an existing host, its host configuration and software policy are retained, but its hardware module is replaced with newly detected target hardware and the `installer-storage` secure-storage policy is applied. Former filesystem UUIDs are not preserved. Device-specific settings in the retained host configuration are not automatically adapted: for example, `personal-laptop` has a KMonad device path tied to its existing laptop. For a different laptop, create a new host with the `laptop` role instead of reusing that host's device-specific configuration.

The installed system keeps the `kettroni` password hash in `/var/lib/nixos/kettroni-password.hash`, outside the Nix store. `users.mutableUsers = false` means a password changed only through the usual runtime `passwd` command may not survive a later activation; update the managed hash file as part of a deliberate password change. The installed root account is locked, SSH is disabled, and graphical autologin is disabled.

The installer copies the exact built source snapshot to `/home/kettroni/nixos` and initializes a new Git repository with a new initial `HEAD`. It does not carry the source checkout's original Git history or remotes. The snapshot contains no credentials. The generated configuration and any later edits on the installed host are local to that machine; they are **not** automatically added back to the laptop's source checkout. To bring changes back, deliberately review and copy selected `hosts/<name>/` generated files or configuration changes, or configure and use a Git remote yourself. There is no automatic push and no copying of secrets.

## Rebuild an existing NixOS installation

Rebuilding an already installed named host is distinct from running `install-host`; it does not perform the installer's disk-replacement workflow. From `/home/kettroni/nixos`, the configured `sw` alias targets the named host. The equivalent explicit command for the laptop is:

```sh
sudo nixos-rebuild switch --flake /home/kettroni/nixos#personal-laptop
```

Use the intended host name in place of `personal-laptop` for another host. This documentation does not activate a rebuild.

## Scope and validation limits

Impermanence remains disabled. No physical disk has been written and no pinned input revision has been updated. The KMonad URL metadata in `flake.lock` was corrected without changing its pinned revision, `narHash`, or package. Keep end-to-end validation outcomes recorded separately in the repository README/current build report; the historical single-host desktop ISO trial is not evidence for this multi-host flow. Physical hardware compatibility and Secure Boot remain unverified. This documentation does not claim that end-to-end installation testing passed or make a blanket readiness claim.
