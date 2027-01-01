;;; snapshot.el --- Explicit editor-state snapshot export -*- lexical-binding: t; -*-

(require 'json)

(defconst eca-elisp-snapshot--keys
  '("j" "k" "<up>" "<down>" "RET" "d" "s" "c" "e" "a" "t" "w" "i" "r" "?" "q"))

(defun eca-elisp-snapshot--symbol-name (value)
  (if (symbolp value) (symbol-name value) "anonymous"))

(defun eca-elisp-snapshot--runtime-directory ()
  (let* ((directory (getenv "XDG_RUNTIME_DIR"))
         (attributes (and directory (file-name-absolute-p directory)
                          (file-directory-p directory)
                          (file-attributes directory 'integer))))
    (unless (and attributes
                 (= (file-attribute-user-id attributes) (user-uid))
                 (= (logand (file-modes directory) #o777) #o700))
      (user-error "XDG_RUNTIME_DIR must be an absolute existing directory owned by you with mode 0700"))
    directory))

(defun eca-elisp-snapshot--map-identity (map)
  (let (labels)
    (when (eq map (current-local-map))
      (push "current-local-map" labels))
    (when (eq map (current-global-map))
      (push "current-global-map" labels))
    (dolist (entry minor-mode-map-alist)
      (when (and (consp entry) (eq map (cdr entry)))
        (push "minor-mode-map-alist" labels)))
    (if labels (vconcat (nreverse labels)) "anonymous")))

(defun eca-elisp-snapshot--active-maps ()
  (let ((ordinal 0) result)
    (dolist (map (current-active-maps t))
      (push `(("ordinal" . ,ordinal)
              ("identity" . ,(eca-elisp-snapshot--map-identity map))) result)
      (setq ordinal (1+ ordinal)))
    (vconcat (nreverse result))))

(defun eca-elisp-snapshot--active-minor-modes ()
  (let (result)
    (dolist (mode minor-mode-list)
      (when (and (symbolp mode) (boundp mode) (symbol-value mode))
        (push (symbol-name mode) result)))
    (vconcat (nreverse result))))

(defun eca-elisp-snapshot--bindings ()
  (vconcat
   (mapcar (lambda (key)
             (let ((command (key-binding (kbd key))))
               `(("key" . ,key)
                 ("command" . ,(eca-elisp-snapshot--symbol-name command)))))
           eca-elisp-snapshot--keys)))

;;;###autoload
(defun eca-elisp-snapshot ()
  "Export a minimal snapshot of the current editor state as JSON."
  (interactive)
  (let* ((directory (eca-elisp-snapshot--runtime-directory))
         (destination (expand-file-name "eca-elisp-snapshot.json" directory))
         (temporary nil)
         (snapshot
          (append
           `(("timestamp" . ,(float-time))
             ("major_mode" . ,(symbol-name major-mode))
             ("minor_modes" . ,(eca-elisp-snapshot--active-minor-modes)))
           (when (and (boundp 'meow--current-state)
                      (symbolp meow--current-state))
             `(("meow_state" . ,(symbol-name meow--current-state))))
           `(("active_maps" . ,(eca-elisp-snapshot--active-maps))
             ("bindings" . ,(eca-elisp-snapshot--bindings))))))
    (unwind-protect
        (progn
          (setq temporary (make-temp-file
                           (expand-file-name ".eca-elisp-snapshot-" directory)))
          (set-file-modes temporary #o600)
          (let ((coding-system-for-write 'utf-8-unix))
            (with-temp-file temporary
              (insert (json-encode snapshot))))
          (set-file-modes temporary #o600)
          (rename-file temporary destination t)
          (setq temporary nil)
          (message "Editor snapshot written to %s" destination))
      (when (and temporary (file-exists-p temporary))
        (delete-file temporary)))))

(provide 'snapshot)
;;; snapshot.el ends here
