;;; mobile-tests.el --- Isolated ERT tests for the mobile projection -*- lexical-binding: t; -*-

(require 'ert)
(require 'cl-lib)
(require 'org)

(add-to-list 'load-path
             (expand-file-name "../lisp"
                               (file-name-directory (or load-file-name buffer-file-name))))
(require 'arki-mobile)

(defmacro arki-mobile-test-with-root (&rest body)
  "Run BODY with a temporary Arki root and clean up afterward."
  (declare (indent 0) (debug t))
  `(let* ((root (make-temp-file "arki-mobile-test-" t))
          (arki-root root))
     (unwind-protect (progn ,@body)
       (delete-directory root t))))

(defun arki-mobile-test--write (name text)
  (with-temp-file (expand-file-name name arki-root)
    (insert text)))

(defun arki-mobile-test--request (op &rest fields)
  (arki-mobile-request (cons (cons 'op op) fields)))

(ert-deftest arki-mobile-test-private-data-is-never-projected ()
  (arki-mobile-test-with-root
    (arki-mobile-test--write
     "inbox.org"
     (concat "* TODO Original private heading PRIVATE_CANARY\n"
             ":PROPERTIES:\n:ARKI_SHARED_TITLE: Milk\n:NOTES: PRIVATE_CANARY\n:OWNER: PRIVATE_CANARY\n:END:\n"
             "** TODO Private child PRIVATE_CANARY\n"
             ":PROPERTIES:\n:ARKI_SHARED_TITLE: PRIVATE_CANARY\n:END:\n"
             "* TODO Unmarked private PRIVATE_CANARY\n"
             "* TODO Tagged private PRIVATE_CANARY :private:\n"
             ":PROPERTIES:\n:ARKI_SHARED_TITLE: PRIVATE_CANARY\n:END:\n"))
    (arki-mobile-test--write
     "shopping.org"
     "* DONE Private original heading PRIVATE_CANARY\n:PROPERTIES:\n:ARKI_SHARED_TITLE: Pears\n:END:\n")
    (let* ((list (arki-mobile-test--request "list"))
           (search (arki-mobile-request '((op . "search") (query . "mIlK"))))
           (private-search (arki-mobile-request '((op . "search") (query . "private canary"))))
           (summary (arki-mobile-test--request "summary"))
           (widget (arki-mobile-test--request "widget"))
           (responses (list list search private-search summary widget))
           (serialized (mapconcat #'prin1-to-string responses "\n")))
      (should-not (string-match-p "PRIVATE_CANARY" serialized))
      (should-not (string-match-p "Original private heading" serialized))
      (should-not (string-match-p "Private original heading" serialized))
      (should (equal (mapcar (lambda (item) (alist-get 'title item))
                             (append (alist-get 'items list) nil))
                     '("Milk" "Pears")))
      (should (equal (mapcar (lambda (item) (alist-get 'title item))
                             (append (alist-get 'items search) nil))
                     '("Milk")))
      (should (equal (alist-get 'items private-search) []))
      (should (= (alist-get 'open summary) 1))
      (should (= (alist-get 'done summary) 1))
      (should (equal (mapcar (lambda (item) (alist-get 'title item))
                             (append (alist-get 'items widget) nil))
                     '("Milk"))))))

(ert-deftest arki-mobile-test-rejects-unsupported-and-malformed-requests ()
  (arki-mobile-test-with-root
    (should (equal (arki-mobile-test--request "read" (cons 'file "inbox.org"))
                   '((status . "invalid"))))
    (should (equal (arki-mobile-test--request "list" (cons 'extra t))
                   '((status . "invalid"))))
    (should (equal (arki-mobile-request
                    '((op . "capture") (title . "Oats") (id . "not-a-valid-id")))
                   '((status . "invalid"))))
    (should (equal (arki-mobile-request
                    '((op . "capture") (title . "Oats\nPRIVATE_CANARY")
                      (id . "0123456789abcdef0123456789abcdef")))
                   '((status . "invalid"))))))

(ert-deftest arki-mobile-test-capture-replay-stores-one-visible-label ()
  (arki-mobile-test-with-root
    (let* ((id "0123456789abcdef0123456789abcdef")
           (first (arki-mobile-request `((op . "capture") (title . "Oats") (id . ,id))))
           (again (arki-mobile-request `((op . "capture") (title . "Oats") (id . ,id))))
           (changed (arki-mobile-request `((op . "capture") (title . "Changed") (id . ,id))))
           (list (arki-mobile-test--request "list")))
      (should (equal first '((status . "ok"))))
      (should (equal again '((status . "ok"))))
      (should (equal changed '((status . "reused"))))
      (should (equal (mapcar (lambda (item) (alist-get 'title item))
                             (append (alist-get 'items list) nil))
                     '("Oats"))))))

(provide 'mobile-tests)
;;; mobile-tests.el ends here
