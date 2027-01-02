;;; arki-remote.el --- Remote Arki files -*- lexical-binding: t; -*-

(require 'arki-core)
(require 'cl-lib)
(require 'json)
(require 'org-id)
(require 'subr-x)

(defvar arki-remote-command nil
  "Explicit argv list used for Arki RPC, or nil for the safe default.")

(defconst arki-remote-allowed-files
  '("tasks.org" "inbox.org" "calendar.org" "appointments.org" "shopping.org"))

(defvar-local arki-remote-file nil)
(defvar-local arki-remote-revision nil)
(defvar-local arki-remote--pending nil)
(defvar-local arki-remote--pending-text nil)
(defvar-local arki-remote--conflict nil)

(define-error 'arki-remote-conflict "Arki revision conflict" 'user-error)

(defvar arki-remote-mode-map
  (let ((map (make-sparse-keymap)))
    (define-key map (kbd "C-x C-s") #'arki-remote-save)
    map))

(define-minor-mode arki-remote-mode
  "Edit an Arki file through the Arki RPC service."
  :lighter " ArkiRemote" :keymap arki-remote-mode-map)

(defun arki-remote--command ()
  (cond
   (arki-remote-command
    (unless (and (listp arki-remote-command)
                 (cl-every #'stringp arki-remote-command)
                 arki-remote-command)
      (user-error "arki-remote-command must be a nonempty argv list of strings"))
    arki-remote-command)
   ((null arki-endpoint) '("arki-rpc"))
   ((and (stringp arki-endpoint)
         (string-match-p "\\`[A-Za-z0-9][A-Za-z0-9._-]*\\'" arki-endpoint))
    (list "ssh" "-o" "BatchMode=yes" "-o" "StrictHostKeyChecking=yes"
          "-o" "ConnectTimeout=5" "-o" "ClearAllForwardings=yes"
          "-o" "ForwardAgent=no" arki-endpoint "arki-rpc"))
   (t (user-error "Unsafe Arki endpoint; use a simple SSH alias"))))

(defun arki-remote-call (request)
  "Send REQUEST alist as JSON and return the server response alist."
  (let* ((stdout (generate-new-buffer " *arki-rpc-output*"))
         (stderr (generate-new-buffer " *arki-rpc-error*"))
         (process-connection-type nil)
         process
         (deadline (+ (float-time) 15.0)) response line)
    (unwind-protect
        (condition-case err
            (progn
              (setq process
                    (make-process :name "arki-rpc" :command (arki-remote--command)
                                  :buffer stdout :stderr stderr :coding 'utf-8-unix
                                  :connection-type 'pipe :noquery t :sentinel #'ignore))
              (condition-case nil
                  (progn
                    (process-send-string process (concat (json-serialize request) "\n"))
                    (process-send-eof process))
                (error (user-error "Arki server offline: could not send request")))
              (while (and (null (setq line
                                      (with-current-buffer stdout
                                        (goto-char (point-min))
                                        (when (search-forward "\n" nil t)
                                          (buffer-substring-no-properties (point-min) (1- (point)))))))
                          (process-live-p process) (< (float-time) deadline))
                (accept-process-output process (min 0.1 (max 0 (- deadline (float-time))))))
              (unless line (user-error "Arki server offline or timed out; no response received"))
              (condition-case nil
                  (setq response (json-parse-string line :object-type 'alist :array-type 'list
                                                    :null-object nil :false-object :false))
                (error (user-error "Arki server offline: malformed response")))
              (unless (and (listp response) response)
                (user-error "Arki server offline: malformed response"))
              (let ((status (alist-get 'status response)))
                (unless (equal status "ok")
                  (cond
                   ((equal status "conflict")
                    (setq arki-remote--conflict t)
                    (signal 'arki-remote-conflict
                            '("Arki revision conflict; reconcile before saving")))
                   ((equal status "reused")
                    (user-error "Arki request ID was already used; save status is unknown"))
                   (t (user-error "Arki server offline or request failed: %s" (or status "no status"))))))
              response)
          (file-missing (user-error "Arki server offline: executable or file missing"))
          (arki-remote-conflict (signal (car err) (cdr err))))
      (when (and process (process-live-p process)) (delete-process process))
      (when-let* ((pipe (and (buffer-live-p stderr) (get-buffer-process stderr))))
        (delete-process pipe))
      (when (buffer-live-p stdout) (kill-buffer stdout))
      (when (buffer-live-p stderr) (kill-buffer stderr)))))

(defun arki-remote-open (file)
  "Open allowed remote FILE in a dedicated, non-visiting Org buffer."
  (interactive (list (completing-read "Remote Arki file: " arki-remote-allowed-files nil t)))
  (unless (member file arki-remote-allowed-files)
    (user-error "Not an allowed Arki file: %s" file))
  (let* ((command (arki-remote--command))
         (response (arki-remote-call `((op . "read") (file . ,file))))
         (text (alist-get 'text response))
         (revision (alist-get 'revision response))
         (buffer (get-buffer-create (format "*Arki remote: %s*" file))))
    (unless (and (stringp text) revision)
      (user-error "Arki server offline: read response lacks text or revision"))
    (when (and (buffer-live-p buffer) (buffer-modified-p buffer))
      (user-error "Remote buffer is modified; save or kill it before reopening"))
    (with-current-buffer buffer
      (let ((inhibit-read-only t))
        (save-restriction
          (widen)
          (erase-buffer)
          (insert text)))
      (org-mode)
      (setq-local arki-remote-command (copy-sequence command)
                  buffer-file-name nil
                  arki-remote-file file
                  arki-remote-revision revision
                  arki-remote--pending nil
                  arki-remote--pending-text nil
                  arki-remote--conflict nil
                  enable-local-variables nil
                  enable-local-eval nil
                  org-confirm-babel-evaluate t)
      (setq buffer-undo-list nil)
      (goto-char (point-min))
      (set-buffer-modified-p nil)
      (arki-remote-mode 1))
    (pop-to-buffer buffer)))

(defun arki-remote-save ()
  "Save the widened remote buffer with conflict-safe request replay."
  (interactive)
  (unless (and arki-remote-mode arki-remote-file)
    (user-error "This is not an Arki remote buffer"))
  (let ((text (save-restriction
               (widen)
               (buffer-substring-no-properties (point-min) (point-max)))))
    (when (and arki-remote--pending
               (not (equal text arki-remote--pending-text)))
      (user-error "Save status is unknown; undo edits to the exact pending text before retrying"))
    (unless arki-remote--pending
      (setq arki-remote--pending
            `((op . "put") (file . ,arki-remote-file) (text . ,text)
              (base . ,arki-remote-revision) (id . ,(org-id-uuid))))
      (setq arki-remote--pending-text text))
    (let ((response (arki-remote-call arki-remote--pending)))
      (let ((revision (alist-get 'revision response)))
        (unless revision (user-error "Arki server offline: put response lacks revision"))
        (setq arki-remote-revision revision
              arki-remote--pending nil
              arki-remote--pending-text nil
              arki-remote--conflict nil)
        (when (equal text
                     (save-restriction
                       (widen)
                       (buffer-substring-no-properties (point-min) (point-max))))
          (set-buffer-modified-p nil))
        (message "Saved %s remotely" arki-remote-file)))))

(defun arki-remote--show-server-text (file text)
  "Display server TEXT for FILE in a separate read-only buffer."
  (let ((buffer (generate-new-buffer (format "*Arki server copy: %s*" file))))
    (with-current-buffer buffer
      (insert text)
      (org-mode)
      (setq-local buffer-file-name nil)
      (read-only-mode 1))
    (pop-to-buffer buffer)))

(defun arki-remote-compare ()
  "Open a read-only server copy in a separate buffer for conflict comparison."
  (interactive)
  (unless arki-remote-file (user-error "This is not an Arki remote buffer"))
  (let* ((file arki-remote-file)
         (response (arki-remote-call `((op . "read") (file . ,file))))
         (text (alist-get 'text response)))
    (unless (stringp text) (user-error "Malformed Arki read response"))
    (arki-remote--show-server-text file text)))

(defun arki-remote-reconcile ()
  "Adopt the latest server revision as the base while preserving local edits."
  (interactive)
  (unless (and arki-remote-mode arki-remote-file)
    (user-error "This is not an Arki remote buffer"))
  (unless arki-remote--conflict
    (user-error "Reconciliation is only available after a revision conflict"))
  (let* ((file arki-remote-file)
         (response (arki-remote-call `((op . "read") (file . ,file))))
         (text (alist-get 'text response))
         (revision (alist-get 'revision response)))
    (unless (and (stringp text) revision)
      (user-error "Arki server offline: read response lacks text or revision"))
    (save-current-buffer
      (save-selected-window
        (arki-remote--show-server-text file text)))
    (when (yes-or-no-p
           "Use displayed server revision as base? Keep local edits; review and merge before saving. ")
      (setq arki-remote-revision revision
            arki-remote--pending nil
            arki-remote--pending-text nil
            arki-remote--conflict nil)
      (message "Server revision adopted as base; local edits preserved. Review and merge before saving."))))

(provide 'arki-remote)
;;; arki-remote.el ends here
