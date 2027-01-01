{ writeShellScriptBin, emacsPackagesFor, emacs-git, coreutils }:
let
  runtime = (emacsPackagesFor emacs-git).emacsWithPackages (ep: [ ep.elisp-dev-mcp ep.mcp-server-lib ep.meow ]);
in
writeShellScriptBin "eca-elisp-mcp" ''
  set -eu
  umask 077
  export ELISP_SNAPSHOT="''${XDG_RUNTIME_DIR:-}/eca-elisp-snapshot.json"
  HOME=$(${coreutils}/bin/mktemp -d)
  export HOME
  trap '${coreutils}/bin/rm -rf "$HOME"' EXIT
  cd "$HOME"
  ${runtime}/bin/emacs --batch --no-init-file -l ${./server.el}
''
