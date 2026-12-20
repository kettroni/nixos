{ lib, stdenvNoCC, python3, makeWrapper, nix, git }:
let
  python = python3.withPackages (ps: [ ps.mcp ]);
in
stdenvNoCC.mkDerivation {
  pname = "nixos-config-mcp";
  version = "0.1.0";
  src = ./.;

  nativeBuildInputs = [ makeWrapper ];
  dontBuild = true;
  doCheck = true;
  nativeCheckInputs = [ python git ];

  checkPhase = ''
    runHook preCheck
    PYTHONDONTWRITEBYTECODE=1 ${python}/bin/python -m unittest discover -s tests -v
    runHook postCheck
  '';

  installPhase = ''
    runHook preInstall
    install -D -m 0644 core.py "$out/libexec/nixos-config-mcp/core.py"
    install -D -m 0644 server.py "$out/libexec/nixos-config-mcp/server.py"
    install -D -m 0644 activate.py "$out/libexec/nixos-config-mcp/activate.py"
    makeWrapper ${python}/bin/python "$out/bin/nixos-config-mcp" \
      --add-flags "$out/libexec/nixos-config-mcp/server.py" \
      --unset PYTHONPATH \
      --unset PYTHONHOME \
      --set PYTHONNOUSERSITE 1 \
      --set PYTHONDONTWRITEBYTECODE 1 \
      --set NIXOS_MCP_ACTIVATE_HELPER "$out/libexec/nixos-config-mcp/activate" \
      --prefix PATH : ${lib.makeBinPath [ nix git ]}
    makeWrapper ${python}/bin/python "$out/libexec/nixos-config-mcp/activate" \
      --add-flags "-I $out/libexec/nixos-config-mcp/activate.py" \
      --set PYTHONDONTWRITEBYTECODE 1
    runHook postInstall
  '';

  meta = {
    description = "Controlled MCP interface for this NixOS configuration";
    platforms = [ "x86_64-linux" ];
    mainProgram = "nixos-config-mcp";
  };
}
