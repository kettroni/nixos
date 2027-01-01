;;; arki-agenda.el --- Arki agenda and task operations -*- lexical-binding: t; -*-

(require 'arki-capture)
(require 'org)
(require 'org-agenda)
(require 'org-clock)
(require 'time-date)

(defun arki-agenda--files ()
  "Validate Arki data and return its existing Org paths."
  (arki-validate)
  (let ((files (arki-files)))
    (unless files
      (user-error "Arki has no Org files configured"))
    (dolist (file files)
      (unless (and (stringp file) (file-exists-p file))
        (user-error "Arki Org path does not exist: %S" file)))
    files))

(defvar-local arki-agenda-view nil "View symbol shown in an Arki agenda buffer.")
(defvar-local arki-agenda--meow-hook-active nil)

(defvar arki-agenda-mode-map
  (let ((map (make-sparse-keymap)))
    (define-key map (kbd "j") #'org-agenda-next-item)
    (define-key map (kbd "<down>") #'org-agenda-next-item)
    (define-key map (kbd "C-n") #'org-agenda-next-item)
    (define-key map (kbd "k") #'org-agenda-previous-item)
    (define-key map (kbd "<up>") #'org-agenda-previous-item)
    (define-key map (kbd "C-p") #'org-agenda-previous-item)
    (define-key map (kbd "RET") #'org-agenda-switch-to)
    (define-key map (kbd "q") #'org-agenda-quit)
    (define-key map (kbd "t") #'arki-today)
    (define-key map (kbd "w") #'arki-week)
    (define-key map (kbd "r") #'arki-agenda-refresh)
    (define-key map (kbd "g") #'arki-agenda-refresh)
    (define-key map (kbd "?") #'arki-agenda-help)
    (define-key map (kbd "i") #'arki-agenda-inbox)
    (define-key map (kbd "c") #'arki-agenda-capture)
    (define-key map (kbd "d") #'arki-agenda-complete)
    (define-key map (kbd "s") #'arki-agenda-reschedule)
    (define-key map (kbd "a") #'arki-agenda-assign)
    (define-key map (kbd "e") #'arki-agenda-edit-property)
    map)
  "Keymap for Arki agenda buffers.")

(define-minor-mode arki-agenda-mode
  "Arki-specific navigation and actions for agenda buffers."
  :lighter " Arki" :keymap arki-agenda-mode-map
  (if arki-agenda-mode
      (progn
        (setq-local buffer-read-only t)
        (setq-local minor-mode-overriding-map-alist
                    (assq-delete-all 'arki-agenda-mode minor-mode-overriding-map-alist))
        (push (cons 'arki-agenda-mode arki-agenda-mode-map)
              minor-mode-overriding-map-alist)
        (when (bound-and-true-p meow-mode) (meow-mode -1))
        (unless arki-agenda--meow-hook-active
          (setq arki-agenda--meow-hook-active t)
          (add-hook 'meow-mode-hook #'arki-agenda--disable-meow nil t)))
    (setq-local minor-mode-overriding-map-alist
                (assq-delete-all 'arki-agenda-mode minor-mode-overriding-map-alist))
    (when arki-agenda--meow-hook-active
      (remove-hook 'meow-mode-hook #'arki-agenda--disable-meow t)
      (setq arki-agenda--meow-hook-active nil))))

(defun arki-agenda--disable-meow ()
  (when (and arki-agenda-mode (bound-and-true-p meow-mode))
    (meow-mode -1)))

(defun arki-agenda--enable (view)
  (with-current-buffer (get-buffer "*Arki Agenda*")
    (setq-local arki-agenda-view view)
    (setq-local header-line-format
                "Arki: j/k or arrows/C-n/C-p move · RET open · t today · w week · r/g refresh · i inbox · c capture · d done · s schedule · a assign · e property · ? help · q quit")
    (arki-agenda-mode 1)
    (goto-char (point-min))
    (ignore-errors (org-agenda-next-item 1))))

(defun arki-agenda-help ()
  (interactive)
  (message "Arki agenda: j/k or arrows/C-n/C-p move; RET open; t today; w week; r/g refresh; i inbox; c capture; d done; s schedule; a assign; e property; q quit"))

(defun arki-agenda-refresh (&optional marker)
  (interactive)
  (let ((marker (or marker (ignore-errors (copy-marker (arki-agenda--source-marker))))))
    (pcase arki-agenda-view
      ('today (arki-today)) ('week (arki-week)) ('inbox (arki-agenda-inbox))
      (_ (user-error "Unknown Arki agenda view")))
    (when (and (markerp marker) (marker-buffer marker))
      (with-current-buffer (get-buffer "*Arki Agenda*")
        (let ((position
               (save-excursion
                 (goto-char (point-min))
                 (catch 'found
                   (while (not (eobp))
                     (when (or (equal marker (get-text-property (point) 'org-hd-marker))
                               (equal marker (get-text-property (point) 'org-marker)))
                       (throw 'found (point)))
                     (forward-line 1))
                   nil))))
          (when position (goto-char position)))))))

(defun arki-agenda--source-marker ()
  (let ((marker (or (get-text-property (point) 'org-hd-marker)
                    (get-text-property (point) 'org-marker))))
    (unless (and (markerp marker) (marker-buffer marker))
      (user-error "No valid live source heading at this agenda item"))
    marker))

(defun arki-agenda--dispatch (command &optional args)
  (let* ((marker (copy-marker (arki-agenda--source-marker)))
         (source (marker-buffer marker)))
    (with-current-buffer source
      (save-restriction
        (widen)
        (save-excursion
          (goto-char marker)
          (org-back-to-heading t)
          (if args (apply command args) (call-interactively command)))))
    (arki-agenda-refresh marker)))

(defun arki-agenda-complete () (interactive) (arki-agenda--dispatch #'arki-complete))
(defun arki-agenda-reschedule () (interactive) (arki-agenda--dispatch #'arki-reschedule))
(defun arki-agenda-assign () (interactive) (arki-agenda--dispatch #'arki-assign))

(defun arki-agenda-edit-property (property value)
  (interactive
   (let* ((property (completing-read "Property: " '("OWNER" "PARTICIPANTS" "EFFORT" "LOCATION") nil t))
          (marker (arki-agenda--source-marker))
          (old (with-current-buffer (marker-buffer marker)
                 (org-entry-get marker property))))
     (list property (read-string (format "%s (blank removes): " property) old))))
  (unless (member property '("OWNER" "PARTICIPANTS" "EFFORT" "LOCATION"))
    (user-error "Unsupported property: %s" property))
  (unless (and (stringp value) (not (string-match-p "[\n\r]" value)))
    (user-error "Property values must be single-line strings"))
  (when (and (equal property "EFFORT") (not (string-empty-p value))
             (not (and (arki-agenda--minutes value)
                       (< (string-to-number (cadr (split-string value ":"))) 60))))
    (user-error "EFFORT must use valid H:MM format"))
  (arki-agenda--dispatch
   (lambda (property value)
     (arki-with-edit
       (if (string-empty-p (string-trim value))
           (org-entry-delete nil property)
         (org-entry-put nil property (string-trim value)))))
   (list property value)))

(defun arki-agenda-capture ()
  (interactive)
  (save-window-excursion (call-interactively #'arki-capture))
  (arki-agenda-refresh))

(defun arki-today ()
  "Show today's Arki agenda."
  (interactive)
  (let ((org-agenda-files (arki-agenda--files))
        (org-agenda-buffer-tmp-name "*Arki Agenda*")
        (org-agenda-span 1)
        (org-agenda-start-on-weekday nil)
        (org-agenda-prefix-format '((agenda . " %?-12t %b "))))
    (org-agenda-list nil nil 1)
    (arki-agenda--enable 'today)))

(defun arki-week ()
  "Show this Monday-starting week's Arki agenda."
  (interactive)
  (let ((org-agenda-files (arki-agenda--files))
        (org-agenda-buffer-tmp-name "*Arki Agenda*")
        (org-agenda-span 'week)
        (org-agenda-start-on-weekday 1)
        (org-agenda-prefix-format '((agenda . " %?-12t %b "))))
    (org-agenda-list nil nil 'week)
    (arki-agenda--enable 'week)))

(defun arki-agenda-inbox ()
  "Show only inbox.org in the dedicated Arki agenda buffer."
  (interactive)
  (arki-validate)
  (let ((inbox (expand-file-name "inbox.org" arki-root))
        (org-agenda-buffer-tmp-name "*Arki Agenda*")
        (org-agenda-prefix-format '((todo . " "))))
    (unless (member inbox (arki-files))
      (user-error "Arki inbox is not configured"))
    (let ((org-agenda-files (list inbox)))
      (org-todo-list))
    (arki-agenda--enable 'inbox)))

(defun arki-inbox ()
  "Open inbox.org directly."
  (interactive)
  (arki-validate)
  (let ((inbox (expand-file-name "inbox.org" arki-root)))
    (unless (member inbox (arki-files))
      (user-error "Arki inbox is not configured"))
    (find-file inbox)
    (goto-char (point-min))))

(defun arki-dashboard ()
  "Open the Arki task menu."
  (interactive)
  (let ((choice (read-char-choice
                 "Arki: [t]oday [w]eek [c]apture [i]nbox [q]uit: " '(?t ?w ?c ?i ?q))))
    (pcase choice
      (?t (arki-today))
      (?w (arki-week))
      (?c (call-interactively #'arki-capture))
      (?i (arki-inbox))
      (?q nil))))

(defun arki-agenda--minutes (effort)
  "Convert Org EFFORT text H:MM to minutes."
  (when (and effort (string-match "\\`\\([0-9]+\\):\\([0-9][0-9]\\)\\'" effort))
    (+ (* 60 (string-to-number (match-string 1 effort)))
       (string-to-number (match-string 2 effort)))))

(defun arki-reserved-minutes ()
  "Return the current heading's EFFORT in minutes, without summing children."
  (save-excursion
    (org-back-to-heading t)
    (let ((effort (org-entry-get nil "EFFORT")))
      (or (arki-agenda--minutes effort)
          (and effort (user-error "EFFORT must use H:MM format: %s" effort))
          0))))

(defun arki-agenda--done-p ()
  "Return non-nil if point is on a completed heading."
  (member (org-get-todo-state) org-done-keywords))

(defun arki-agenda--fixed-p ()
  "Return non-nil if the current heading is explicitly fixed."
  (or (org-entry-get nil "ARKI_FIXED")
      (org-entry-get nil "FIXED")))

(defun arki-agenda--shift-direct-children (new-time parent-effort)
  "Shift eligible direct children to NEW-TIME plus each OFFSET_MIN and warn on overruns."
  (let ((parent-level (org-outline-level))
        (warnings nil))
    (org-map-entries
     (lambda ()
       (when (= (org-outline-level) (1+ parent-level))
         (unless (arki-agenda--done-p)
           (let* ((scheduled (org-entry-get nil "SCHEDULED"))
                  (raw (org-entry-get nil "OFFSET_MIN"))
                  (offset (and raw (if (string-match-p (rx bos (+ digit) eos) raw)
                                       (string-to-number raw)
                                     (user-error "Invalid OFFSET_MIN"))))
                  (effort (org-entry-get nil "EFFORT"))
                  (minutes (and effort (arki-agenda--minutes effort)))
                  (fixed (arki-agenda--fixed-p)))
             (when (and fixed scheduled)
               (push (format "Fixed child not shifted: %s" (org-get-heading t t t t)) warnings))
             (when (and (not fixed) offset)
               (let ((shifted (time-add new-time (seconds-to-time (* 60 offset)))))
                 (org-schedule nil (format-time-string "%Y-%m-%d %H:%M" shifted))
                 (when (and minutes (> parent-effort 0) (> (+ offset minutes) parent-effort))
                   (push (format "Possible overrun: %s (%d min)" (org-get-heading t t t t) minutes) warnings))))))))
     nil 'tree)
    (dolist (warning (nreverse warnings)) (display-warning 'arki warning))))

(defun arki-reschedule (stamp)
  "Schedule the current heading at STAMP and shift eligible direct children."
  (interactive (list (org-read-date t nil nil "New date and time: ")))
  (unless (and (string-match-p
                (rx bos (= 4 digit) "-" (= 2 digit) "-" (= 2 digit) " "
                    (= 2 digit) ":" (= 2 digit) eos) stamp)
               (equal stamp
                      (format-time-string "%Y-%m-%d %H:%M"
                                          (org-time-string-to-time stamp))))
    (user-error "Expected YYYY-MM-DD HH:MM"))
  (arki-with-edit
    (org-back-to-heading t)
    (org-schedule nil stamp)
    (arki-agenda--shift-direct-children (org-time-string-to-time stamp)
                                        (arki-reserved-minutes))))

(defun arki-agenda--mark-done ()
  "Mark the current heading done using Org's native TODO/repeater behavior."
  (let ((done (car org-done-keywords)))
    (when (and done (org-get-todo-state))
      (org-todo done))))

(defun arki-complete (&optional group)
  "Complete the current heading; with prefix GROUP, complete timed child steps too.
Native Org repeater handling is left to `org-todo'."
  (interactive "P")
  (arki-with-edit
    (org-back-to-heading t)
    (when group
      (let ((level (org-outline-level)))
        (org-map-entries
         (lambda ()
           (when (and (= (org-outline-level) (1+ level))
                      (org-entry-get nil "SCHEDULED")
                      (org-get-todo-state)
                      (not (arki-agenda--done-p)))
             (arki-agenda--mark-done)))
         nil 'tree)))
    (arki-agenda--mark-done)))

(provide 'arki-agenda)
;;; arki-agenda.el ends here
