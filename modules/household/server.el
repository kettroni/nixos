;;; server.el --- Local Arki server configuration -*- lexical-binding: t; -*-

(setq enable-local-variables nil
      enable-local-eval nil
      org-confirm-babel-evaluate t
      org-id-locations-file "/run/arki/org-id-locations"
      server-use-tcp nil
      debug-on-error nil)

(require 'arki-core)
(require 'org-agenda-api)
(require 'arki-rpc)

(let ((root (getenv "ARKI_ROOT")))
  (unless root
    (user-error "ARKI_ROOT must name an existing absolute directory"))
  (setq arki-root root)
  (setq org-directory (arki--root-directory)))

(let ((socket (getenv "ARKI_SOCKET")))
  (unless socket
    (user-error "ARKI_SOCKET must name the Arki RPC socket"))
  (arki-rpc-start socket))

(when-let ((socket (getenv "ARKI_MOBILE_SOCKET")))
  (require 'arki-mobile)
  (arki-rpc-start socket #'arki-mobile-request))

(provide 'arki-server)
