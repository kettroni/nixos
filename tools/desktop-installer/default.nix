{ lib, stdenvNoCC, python3, makeWrapper, util-linux, cryptsetup, parted
, dosfstools, e2fsprogs, nix, nixos-install-tools, mkpasswd, coreutils, systemd, git
, configSource }:

let
  runtimePackages = [ util-linux cryptsetup parted dosfstools e2fsprogs nix nixos-install-tools mkpasswd coreutils systemd git ];
  runtimePath = lib.makeBinPath runtimePackages;
in
stdenvNoCC.mkDerivation {
  pname = "install-host";
  version = "1.0";
  src = ./.;
  nativeBuildInputs = [ makeWrapper ];
  nativeCheckInputs = [ python3 ];
  doCheck = true;

  checkPhase = ''
    runHook preCheck
    for tool in nix nix-store lsblk parted partprobe udevadm cryptsetup mkfs.ext4 mkfs.fat mount umount mkpasswd nixos-generate-config nixos-install git sync; do
      if ! PATH="${runtimePath}" command -v "$tool" >/dev/null 2>&1; then
        echo "Missing runtime tool: $tool" >&2
        exit 1
      fi
    done
    if ! PATH="${runtimePath}" mkpasswd --method=help 2>&1 | grep -q yescrypt; then
      echo "mkpasswd does not list yescrypt" >&2
      exit 1
    fi
    PYTHONDONTWRITEBYTECODE=1 ${python3}/bin/python -m unittest discover -s tests -v
    runHook postCheck
  '';

  installPhase = ''
    runHook preInstall
    mkdir -p $out/libexec $out/bin
    substitute installer.py $out/libexec/installer.py \
      --replace-fail '@SOURCE@' '${configSource}'
    chmod 0444 $out/libexec/installer.py
    makeWrapper ${python3}/bin/python $out/bin/install-host \
      --add-flags '-I' \
      --add-flags $out/libexec/installer.py \
      --set PATH ${runtimePath} \
      --unset PYTHONPATH --unset PYTHONHOME
    runHook postInstall
  '';

  meta.mainProgram = "install-host";
}
