;;; arki-core.el --- Core helpers for Arki -*- lexical-binding: t; -*-

(require 'org)
(require 'org-id)
(require 'subr-x)

(defvar arki-root nil)
(defvar arki-endpoint nil)
(defvar arki-default-owner "")

(defun arki--root-directory ()
  "Return the validated root directory, or signal a user error."
  (unless (and (stringp arki-root) (file-name-absolute-p arki-root)
               (file-directory-p arki-root))
    (user-error "arki-root must name an existing absolute directory"))
  (directory-file-name (expand-file-name arki-root)))

(defun arki-files ()
  "Return existing regular, non-symlink Org files directly under `arki-root'."
  (let* ((root (arki--root-directory))
         (candidates (directory-files root t "\\.org\\'"))
         result)
    (dolist (file candidates)
      (when (and (not (string-equal (file-name-nondirectory file) "preferences.org"))
                 (not (file-symlink-p file))
                 (file-regular-p file))
        (push (expand-file-name file) result)))
    (nreverse result)))

(defun arki-validate ()
  "Validate IDs across managed files and return an alist of ID to marker."
  (interactive)
  (let ((files (arki-files)) (seen (make-hash-table :test 'equal)) result)
    (dolist (file files)
      (let ((buffer (find-file-noselect file)))
        (with-current-buffer buffer
          (save-restriction
            (widen)
            (org-map-entries
             (lambda ()
               (let ((id (org-entry-get nil "ID")))
                 (when (and id (not (string-empty-p id)))
                   (when (gethash id seen)
                     (user-error "Duplicate local ID: %s" id))
                   (let ((marker (copy-marker (point))))
                     (puthash id marker seen)
                     (push (cons id marker) result)))))
             nil 'file)))))
    (setq result (nreverse result))
    (when (called-interactively-p 'interactive)
      (message "Validated %d Org ID(s)" (length result)))
    result))

(defun arki-open-id (id)
  "Jump to managed heading with ID, after validating all managed IDs."
  (interactive (list (completing-read "Org ID: " (arki-validate) nil t)))
  (let ((entry (assoc id (arki-validate))))
    (unless entry (user-error "No managed heading has ID %s" id))
    (let ((marker (cdr entry)))
      (switch-to-buffer (marker-buffer marker))
      (goto-char marker)
      (org-show-context)
      (org-show-entry))))

(defun arki-copy-link (id)
  "Copy the standard Org ID link for ID."
  (interactive (list (completing-read "Org ID: " (arki-validate) nil t)))
  (unless (assoc id (arki-validate))
    (user-error "No managed heading has ID %s" id))
  (kill-new (concat "id:" id))
  (message "Copied id:%s" id))

(defun arki-reload-preferences ()
  "Read DEFAULT_OWNER from preferences.org without evaluating Lisp."
  (let* ((root (arki--root-directory))
         (file (expand-file-name "preferences.org" root))
         (owner nil))
    (when (file-symlink-p file)
      (user-error "Refusing symlink preferences file: %s" file))
    (when (and (file-exists-p file) (not (file-directory-p file)))
      (with-temp-buffer
        (insert-file-contents file)
        (org-mode)
        (org-map-entries
         (lambda ()
           (when (and (null owner) (org-entry-get nil "DEFAULT_OWNER"))
             (setq owner (org-entry-get nil "DEFAULT_OWNER"))))
         nil nil)))
    (or owner arki-default-owner)))

(defun arki--managed-file-p (file)
  (and (stringp file)
       (member (expand-file-name file) (arki-files))))

(defun arki--assert-clean-disk ()
  (let ((file buffer-file-name)
        (coding-system-for-read buffer-file-coding-system))
    (save-restriction
      (widen)
      (unless (and file (not (buffer-modified-p)) (file-regular-p file)
                   (not (file-symlink-p file))
                   (string= (buffer-substring-no-properties (point-min) (point-max))
                            (with-temp-buffer (insert-file-contents file) (buffer-string))))
        (user-error "Save or reconcile changes before editing with Arki")))))

(defmacro arki-with-edit (&rest body)
  "Safely edit the current managed heading with BODY and save atomically."
  (declare (indent 0) (debug t))
  `(let ((arki--saved-point (copy-marker (point)))
         (arki--heading (copy-marker (save-excursion
                                       (unless (org-at-heading-p)
                                         (user-error "Point must be on an Org heading"))
                                       (point)))))
     (unless (arki--managed-file-p buffer-file-name)
       (user-error "Current file is not a managed Arki file"))
     (arki--assert-clean-disk)
     (arki-validate)
     (save-restriction
       (widen)
       (goto-char arki--heading)
       (atomic-change-group
         ,@body
         (save-buffer)))
     (goto-char arki--saved-point)
     (set-marker arki--saved-point nil)
     (set-marker arki--heading nil)))

(provide 'arki-core)
;;; arki-core.el ends here
