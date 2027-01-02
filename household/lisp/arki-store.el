;;; arki-store.el --- Single-daemon Arki file transactions -*- lexical-binding: t; -*-

(require 'arki-core)
(require 'json)

(defvar arki-store--busy nil
  "Non-nil while the single-daemon store is servicing a request.")

(defconst arki-store--allowed-files
  '("inbox.org" "tasks.org" "calendar.org" "appointments.org" "shopping.org"))

(defun arki-store--json-read (text)
  (let ((json-object-type 'alist)
        (json-array-type 'vector)
        (json-key-type 'symbol))
    (json-read-from-string text)))

(defun arki-store--json-write (object)
  (json-serialize object :null-object nil :false-object :false))

(defun arki-store--get (key object)
  (alist-get key object))

(defun arki-store--root ()
  (arki--root-directory))

(defun arki-store--safe-path (root name &optional missing-ok)
  (let ((path (expand-file-name name root)))
    (when (file-symlink-p path)
      (error "Unsafe Arki store path"))
    (when (and (not missing-ok) (not (file-regular-p path)))
      (error "Unsafe Arki store file"))
    (when (and (file-exists-p path) (not (file-regular-p path)))
      (error "Unsafe Arki store file"))
    path))

(defun arki-store--bytes (text)
  (unless (stringp text) (error "Invalid text"))
  (encode-coding-string text 'utf-8-unix t))

(defun arki-store--decode (bytes)
  (let ((text (decode-coding-string bytes 'utf-8 t)))
    (unless (string= bytes (arki-store--bytes text))
      (error "Invalid UTF-8 data"))
    text))

(defun arki-store--current (path)
  (if (file-exists-p path)
      (let ((bytes (with-temp-buffer
                     (set-buffer-multibyte nil)
                     (insert-file-contents-literally path)
                     (buffer-string))))
        (cons (secure-hash 'sha256 bytes) (arki-store--decode bytes)))
    (cons "missing" "")))

(defun arki-store--ledger (root)
  (let ((dir (expand-file-name ".arki-ledger" root)))
    (when (file-symlink-p dir) (error "Unsafe Arki ledger"))
    (unless (file-exists-p dir)
      (make-directory dir)
      (set-file-modes dir #o700))
    (unless (and (file-directory-p dir)
                 (= (file-modes dir) #o700)
                 (= (file-attribute-user-id (file-attributes dir)) (user-uid)))
      (error "Unsafe Arki ledger"))
    dir))

(defun arki-store--atomic (path bytes)
  (let ((temporary (make-temp-file (expand-file-name ".arki-tmp-" (file-name-directory path))))
        (coding-system-for-write 'no-conversion)
        (write-region-inhibit-fsync nil))
    (unwind-protect
        (progn
          (set-file-modes temporary #o600)
          (let ((write-region-inhibit-fsync nil))
            (write-region bytes nil temporary nil 'silent))
          (set-file-modes temporary #o600)
          (rename-file temporary path t))
      (when (file-exists-p temporary) (delete-file temporary)))))

(defun arki-store--response (status &rest fields)
  (append (list (cons 'status status)) fields))

(defun arki-store--recover (root ledger)
  (let ((pending (expand-file-name "pending.json" ledger)))
    (when (file-exists-p pending)
      (when (file-symlink-p pending) (error "Unsafe pending transaction"))
      (let* ((record (arki-store--json-read
                      (arki-store--decode
                       (with-temp-buffer
                         (set-buffer-multibyte nil)
                         (insert-file-contents-literally pending)
                         (buffer-string)))))
             (id (arki-store--get 'id record))
             (file (arki-store--get 'file record))
             (base (arki-store--get 'base record))
             (target (arki-store--get 'revision record))
             (path (arki-store--safe-path root file t))
             (current (car (arki-store--current path)))
             (receipt (expand-file-name (concat id ".json") ledger)))
        (unless (and (stringp id) (string-match-p "\\`[A-Za-z0-9-]\\{16,80\\}\\'" id)
                     (member file arki-store--allowed-files)
                     (stringp base) (stringp target))
          (error "Invalid pending transaction"))
        (cond
         ((equal current target) (rename-file pending receipt t))
         ((equal current base) (delete-file pending))
         (t (error "Unrecoverable Arki transaction")))))))

(defun arki-store-request (request)
  "Process one alist REQUEST using the Arki single-daemon transaction contract."
  (when arki-store--busy (error "Nested Arki store request"))
  (let ((arki-store--busy t))
    (let* ((op (arki-store--get 'op request))
           (file (arki-store--get 'file request))
           (base (arki-store--get 'base request))
           (id (arki-store--get 'id request))
           (text (arki-store--get 'text request))
           (root (arki-store--root))
           (ledger (arki-store--ledger root)))
      (arki-store--recover root ledger)
      (unless (and (member file arki-store--allowed-files)
                   (member op '("read" "put" "append")))
        (error "Invalid Arki request"))
      (let* ((path (arki-store--safe-path root file t))
             (current (arki-store--current path))
             (revision (car current)))
        (if (equal op "read")
            (arki-store--response "ok" (cons 'revision revision) (cons 'text (cdr current)))
          (unless (and (stringp base) (stringp id)
                       (string-match-p "\\`[A-Za-z0-9-]\\{16,80\\}\\'" id)
                       (stringp text))
            (error "Invalid Arki mutation"))
          (let* ((payload (arki-store--json-write
                           (vector op file base text)))
                 (fingerprint (secure-hash 'sha256 (arki-store--bytes payload)))
                 (receipt (expand-file-name (concat id ".json") ledger)))
            (when (file-symlink-p receipt) (error "Unsafe receipt"))
            (if (file-exists-p receipt)
                (let ((old (arki-store--json-read
                            (arki-store--decode
                             (with-temp-buffer
                               (set-buffer-multibyte nil)
                               (insert-file-contents-literally receipt)
                               (buffer-string))))))
                  (if (equal fingerprint (arki-store--get 'fingerprint old))
                      (arki-store--response "ok" (cons 'revision (arki-store--get 'revision old)) (cons 'replay t))
                    (arki-store--response "reused" (cons 'revision revision))))
              (if (not (equal base revision))
                  (arki-store--response "conflict" (cons 'revision revision))
                (let* ((new-text (if (equal op "append") (concat (cdr current) text) text))
                       (new-bytes (arki-store--bytes new-text))
                       (new-revision (secure-hash 'sha256 new-bytes))
                       (pending (expand-file-name "pending.json" ledger))
                       (before (expand-file-name (concat id ".before") ledger))
                       (record `((fingerprint . ,fingerprint) (id . ,id) (file . ,file)
                                 (base . ,base) (revision . ,new-revision))))
                  (arki-store--atomic before
                                      (if (equal revision "missing") ""
                                        (with-temp-buffer
                                          (set-buffer-multibyte nil)
                                          (insert-file-contents-literally path)
                                          (buffer-string))))
                  (arki-store--atomic pending (arki-store--bytes (arki-store--json-write record)))
                  (arki-store--atomic path new-bytes)
                  (rename-file pending receipt t)
                  (arki-store--response "ok" (cons 'revision new-revision)))))))))))

(provide 'arki-store)
;;; arki-store.el ends here
