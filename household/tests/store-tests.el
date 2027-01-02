;;; store-tests.el --- Isolated store and remote ERT tests -*- lexical-binding: t; -*-

(require 'ert)
(require 'cl-lib)
(require 'arki-store)
(require 'arki-remote)

(defmacro arki-store-test-with-root (&rest body)
  "Run BODY with a temporary store root, always removing it afterward."
  (declare (indent 0) (debug t))
  `(let* ((root (make-temp-file "arki-store-test-" t))
          (arki-root root))
     (unwind-protect (progn ,@body)
       (delete-directory root t))))

(defun arki-store-test--request (op file base id text)
  `((op . ,op) (file . ,file) (base . ,base) (id . ,id) (text . ,text)))

(defun arki-store-test--read (file)
  (arki-store-request `((op . "read") (file . ,file))))

(ert-deftest arki-store-test-append-missing-and-replay-after-put ()
  (arki-store-test-with-root
    (let* ((id "append-request-0001")
           (append (arki-store-test--request "append" "inbox.org" "missing" id "héllo\n"))
           (first (arki-store-request append)))
      (should (equal (alist-get 'status first) "ok"))
      (arki-store-request (arki-store-test--request "put" "inbox.org"
                                                   (alist-get 'revision first)
                                                   "put-request-000001" "later\n"))
      (let ((replay (arki-store-request append)))
        (should (alist-get 'replay replay)))
      (should (equal (alist-get 'text (arki-store-test--read "inbox.org")) "later\n")))))

(ert-deftest arki-store-test-conflicts-reused-id-and-rejected-paths ()
  (arki-store-test-with-root
    (let ((base "missing"))
      (arki-store-request (arki-store-test--request "put" "inbox.org" base
                                                    "writer-one-000001" "one"))
      (should (equal (alist-get 'status
                                (arki-store-request
                                 (arki-store-test--request "put" "inbox.org" base
                                                           "writer-two-000001" "two")))
                     "conflict"))
      (let ((request (arki-store-test--request "put" "tasks.org" "missing"
                                               "reused-request-0001" "original")))
        (arki-store-request request)
        (should (equal (alist-get 'status
                                  (arki-store-request
                                   (arki-store-test--request "put" "tasks.org" "missing"
                                                             "reused-request-0001" "changed")))
                       "reused"))))
    (should-error (arki-store-request
                   (arki-store-test--request "put" "../outside.org" "missing"
                                             "bad-path-request-001" "x")))
    (should-error (arki-store-request
                   (arki-store-test--request "put" "preferences.org" "missing"
                                             "bad-pref-request-0001" "x")))))

(ert-deftest arki-store-test-rejects-symlink-and-missing-root ()
  (arki-store-test-with-root
    (make-symbolic-link "/dev/null" (expand-file-name "inbox.org" root))
    (should-error (arki-store-test--read "inbox.org"))
    (let ((arki-root (expand-file-name "absent" root)))
      (should-error (arki-store-test--read "inbox.org")))))

(ert-deftest arki-store-test-recovers-receipt-rename-crash-on-retry ()
  (arki-store-test-with-root
    (let* ((request (arki-store-test--request "append" "inbox.org" "missing"
                                              "crash-request-000001" "once\n"))
           (rename (symbol-function 'rename-file)))
      (cl-letf (((symbol-function 'rename-file)
                 (lambda (old new &optional ok)
                   (if (and (string-suffix-p "pending.json" old)
                            (string-suffix-p ".json" new))
                       (error "simulated crash")
                     (funcall rename old new ok)))))
        (should-error (arki-store-request request)))
      (should (equal (alist-get 'status (arki-store-request request)) "ok"))
      (should (equal (alist-get 'text (arki-store-test--read "inbox.org")) "once\n")))))

(ert-deftest arki-remote-test-call-false-reports-no-response ()
  (let ((arki-remote-command '("false")))
    (should-error (arki-remote-call '((op . "read") (file . "inbox.org")))
                  :type 'user-error)))

(ert-deftest arki-remote-test-open-save-and-reconcile-preserve-local-edits ()
  (arki-store-test-with-root
    (let ((arki-remote-command '("unused"))
          (buffer nil))
      (cl-letf (((symbol-function 'arki-remote-call)
                 (lambda (request)
                   (let ((response
                          (if (equal (alist-get 'op request) "read")
                              (arki-store-test--read (alist-get 'file request))
                            (arki-store-request request))))
                     (if (equal (alist-get 'status response) "conflict")
                         (progn
                           (setq arki-remote--conflict t)
                           (signal 'arki-remote-conflict
                                   '("Arki revision conflict; reconcile before saving")))
                       response))))
                ((symbol-function 'yes-or-no-p) (lambda (&rest _) t)))
        (setq buffer (arki-remote-open "inbox.org"))
        (with-current-buffer buffer (insert "local"))
        (arki-store-request (arki-store-test--request "put" "inbox.org" "missing"
                                                      "remote-writer-0001" "server"))
        (with-current-buffer buffer
          (should-error (arki-remote-save) :type 'arki-remote-conflict)
          (arki-remote-reconcile)
          (should (equal (buffer-string) "local"))
          (should (equal arki-remote-revision
                         (alist-get 'revision (arki-store-test--read "inbox.org"))))
          (arki-remote-save)
          (should (equal (alist-get 'text (arki-store-test--read "inbox.org")) "local")))))))

(ert-deftest arki-remote-test-call-does-not-prompt-for-live-process-cleanup ()
  (let ((arki-remote-command
         (list shell-file-name "-c"
               "read line; echo '{\"status\":\"ok\",\"revision\":\"missing\",\"text\":\"\"}'; exec sleep 2")))
    (cl-letf (((symbol-function 'yes-or-no-p)
               (lambda (&rest _) (ert-fail "Unexpected process prompt"))))
      (should (equal (alist-get 'revision
                                (arki-remote-call '((op . "read") (file . "inbox.org"))))
                     "missing")))))

(provide 'store-tests)
;;; store-tests.el ends here
