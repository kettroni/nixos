;;; arki-capture.el --- Capture and assignment commands -*- lexical-binding: t; -*-

(require 'arki-core)

(defconst arki-capture-kinds '("inbox" "calendar" "tasks" "appointments" "shopping"))

(defun arki--capture-valid-text-p (value)
  (and (stringp value) (not (string-empty-p (string-trim value)))
       (not (string-match-p "[\n\r]" value))))

(defun arki-capture (title &optional kind owner)
  "Capture TITLE under a new TODO heading in the selected managed KIND file."
  (interactive
   (let ((title (read-string "Title: ")))
     (list title
           (completing-read "Kind: " arki-capture-kinds nil t nil nil "inbox")
           nil)))
  (unless (arki--capture-valid-text-p title)
    (user-error "Title must be nonblank and single-line"))
  (setq title (string-trim title))
  (unless kind
    (setq kind (if (called-interactively-p 'interactive)
                   (completing-read "Kind: " arki-capture-kinds nil t nil nil "inbox")
                 "inbox")))
  (unless (member kind arki-capture-kinds)
    (user-error "Invalid capture kind: %s" kind))
  (when (and owner (not (arki--capture-valid-text-p owner)))
    (user-error "Owner must be nonblank and single-line"))
  (when owner (setq owner (string-trim owner)))
  (let* ((root (arki--root-directory))
         (file (expand-file-name (concat kind ".org") root))
         (effective-owner (or owner (arki-reload-preferences))))
    (when (file-symlink-p file)
      (user-error "Refusing symlink destination: %s" file))
    (when (and (file-exists-p file) (not (file-regular-p file)))
      (user-error "Destination is not a regular file: %s" file))
    ;; Complete all validation before changing any buffer or file.
    (arki-validate)
    (let ((buffer (find-file-noselect file)))
      (prog1
          (with-current-buffer buffer
            (when (buffer-modified-p)
              (user-error "Destination buffer has unsaved edits"))
            (when (file-exists-p file)
              (arki--assert-clean-disk))
            (let ((id (org-id-new)))
              (when (assoc id (arki-validate))
                (user-error "Generated ID is already in use: %s" id))
              (widen)
              (goto-char (point-max))
              (unless (or (= (point-min) (point-max))
                          (eq (char-before) ?\n))
                (insert "\n"))
              (let ((heading (point)))
                (insert "* TODO " title "\n:PROPERTIES:\n:ID: " id "\n")
                (when (and effective-owner
                           (arki--capture-valid-text-p effective-owner))
                  (insert ":OWNER: " (string-trim effective-owner) "\n"))
                (insert ":END:\n")
                (save-buffer)
                (goto-char heading)
                (org-show-entry)
                (org-show-context)))
            (point))
        (switch-to-buffer buffer)))))

(defun arki-assign (owner participants)
  "Set or remove OWNER and PARTICIPANTS on the current managed heading."
  (interactive
   (list (read-string "OWNER (blank removes): "
                      (org-entry-get nil "OWNER"))
         (read-string "PARTICIPANTS (blank removes): "
                      (org-entry-get nil "PARTICIPANTS"))))
  (dolist (value (list owner participants))
    (unless (and (stringp value) (not (string-match-p "[\n\r]" value)))
      (user-error "Property values must be single-line strings")))
  (arki-with-edit
    (if (string-empty-p (string-trim owner))
        (org-entry-delete nil "OWNER")
      (org-entry-put nil "OWNER" (string-trim owner)))
    (if (string-empty-p (string-trim participants))
        (org-entry-delete nil "PARTICIPANTS")
      (org-entry-put nil "PARTICIPANTS" (string-trim participants)))))

(provide 'arki-capture)
;;; arki-capture.el ends here
