;;; server.el --- stdio MCP server for elisp tools -*- lexical-binding: t; -*-

(require 'org-agenda)
(require 'meow)
(require 'mcp-server-lib)
(require 'mcp-server-lib-commands)
(require 'elisp-dev-mcp)
(require 'json)

(setq package-directory-list
      (delq nil
            (mapcar (lambda (directory)
                      (when (and directory
                                 (string-prefix-p "/nix/store/" directory)
                                 (file-directory-p directory))
                        (file-name-as-directory (file-truename directory))))
                    load-path)))
(setq package-user-dir
      (file-name-as-directory
       (expand-file-name ".cache/elisp-mcp-packages" (getenv "HOME"))))
(setq enable-local-variables nil
      enable-local-eval nil)

(elisp-dev-mcp-enable)

(defun elisp-mcp--snapshot ()
  "Return the validated ELISP_SNAPSHOT text."
  (let* ((path (getenv "ELISP_SNAPSHOT"))
         (attributes (and path (file-attributes path))))
    (unless (and path
                 (file-name-absolute-p path)
                 attributes
                 (null (car attributes))
                 (not (file-symlink-p path))
                 (file-regular-p path)
                 (equal (file-attribute-user-id attributes) (user-uid))
                 (= (file-modes path) #o600)
                 (<= (file-attribute-size attributes) (* 64 1024))
                 (<= 0
                     (float-time
                      (time-subtract (current-time)
                                     (file-attribute-modification-time attributes)))
                     300))
      (user-error "Run M-x eca-elisp-snapshot"))
    (with-temp-buffer
      (insert-file-contents path)
      (buffer-string))))

(defun elisp-editor-snapshot ()
  "Return the current validated editor snapshot."
  (elisp-mcp--snapshot))

(mcp-server-lib-register-tool
 #'elisp-editor-snapshot
 :id "elisp-editor-snapshot"
 :description "Read the current validated Emacs Lisp editor snapshot."
 :read-only t
 :server-id elisp-dev-mcp--server-id)

(defun elisp-check-parens (source)
  "Check parentheses in SOURCE without evaluating it.

MCP Parameters:
  source - Emacs Lisp text to check"
  (unless (and (stringp source) (<= (string-bytes source) (* 128 1024)))
    (user-error "SOURCE must be a string no larger than 128 KiB"))
  (with-temp-buffer
    (insert source)
    (set-syntax-table emacs-lisp-mode-syntax-table)
    (condition-case error-data
        (progn
          (check-parens)
          "Parentheses are balanced.")
      (user-error
       (format "Parenthesis check failed at character %d: %s"
               (point) (error-message-string error-data))))))

(mcp-server-lib-register-tool
 #'elisp-check-parens
 :id "elisp-check-parens"
 :description "Check parentheses in SOURCE without evaluating it."
 :read-only t
 :server-id elisp-dev-mcp--server-id)

(mcp-server-lib-start)

(let ((line nil))
  (while (setq line (condition-case nil
                        (read-string "")
                      (end-of-file nil)))
    (let ((response
           (mcp-server-lib-process-jsonrpc line elisp-dev-mcp--server-id)))
      (when response
        (princ response)
        (princ "\n")))))

;;; server.el ends here
