;;; arki-mobile.el --- Read-only mobile projection and capture -*- lexical-binding: t; -*-

(require 'arki-store)
(require 'org)
(require 'cl-lib)

(defun arki-mobile--valid-label (value)
  (when (stringp value)
    (let ((label (string-trim value)))
      (when (and (not (string-empty-p label))
                 (<= (length label) 160)
                 (not (string-match-p "[\11-\15\0-\37\177-\237]" label)))
        label))))

(defun arki-mobile--project-file (file)
  (let* ((response (arki-store-request `((op . "read") (file . ,file))))
         (text (arki-store--get 'text response))
         (items nil))
    (unless (and (equal (arki-store--get 'status response) "ok") (stringp text))
      (error "Arki mobile read failed"))
    (with-temp-buffer
      (insert text)
      (let ((org-use-property-inheritance nil))
        (delay-mode-hooks (org-mode))
        (org-map-entries
         (lambda ()
           (when (and (= (org-outline-level) 1)
                      (member (org-get-todo-state) '("TODO" "DONE"))
                      (null (org-get-tags nil t)))
             (let ((title (arki-mobile--valid-label
                           (org-entry-get nil "ARKI_SHARED_TITLE" nil))))
               (when title
                 (push `((title . ,title)
                         (state . ,(org-get-todo-state))) items)))))
         nil nil)))
    (nreverse items)))

(defun arki-mobile--all-items ()
  (append (arki-mobile--project-file "inbox.org")
          (arki-mobile--project-file "shopping.org")))

(defun arki-mobile--status (status)
  `((status . ,status)))

(defun arki-mobile--exact-keys-p (request keys)
  (and (listp request)
       (proper-list-p request)
       (= (length request) (length keys))
       (cl-every (lambda (entry) (and (consp entry) (memq (car entry) keys))) request)
       (cl-every (lambda (key) (= (cl-count key request :key #'car) 1)) keys)))

(defun arki-mobile--receipt-base (id)
  (let* ((root (arki-store--root))
         (ledger (arki-store--ledger root))
         (path (arki-store--safe-path ledger (concat id ".json") t)))
    (when (file-exists-p path)
      (let ((record (arki-store--json-read
                     (arki-store--decode
                      (with-temp-buffer
                        (set-buffer-multibyte nil)
                        (insert-file-contents-literally path)
                        (buffer-string))))))
        (when (and (equal (arki-store--get 'id record) id)
                   (equal (arki-store--get 'file record) "inbox.org")
                   (stringp (arki-store--get 'base record)))
          (arki-store--get 'base record))))))

(defun arki-mobile--capture (title id)
  (if (not (and (stringp title)
                (not (string-empty-p title))
                (<= (length title) 160)
                (equal title (string-trim title))
                (not (string-match-p "[\11-\15\0-\37\177-\237]" title))
                (stringp id)
                (string-match-p "\\`[[:xdigit:]]\\{32\\}\\'" id)))
      (arki-mobile--status "invalid")
    (let* ((store-id (concat "mobile-" (downcase id)))
           (read (arki-store-request '((op . "read") (file . "inbox.org"))))
           (base (arki-store--get 'revision read))
           (text (concat "\n* TODO Mobile capture\n:PROPERTIES:\n:ARKI_SHARED_TITLE: "
                         title "\n:END:\n"))
           (receipt-base (arki-mobile--receipt-base store-id))
           (response (arki-store-request
                      `((op . "append") (file . "inbox.org")
                        (base . ,(or receipt-base base)) (id . ,store-id)
                        (text . ,text)))))
      (arki-mobile--status (or (arki-store--get 'status response) "invalid")))))

(defun arki-mobile-request (request)
  "Process an exact-schema mobile REQUEST and return only projected data."
  (let ((op (and (listp request) (arki-store--get 'op request))))
    (cond
     ((and (equal op "list") (arki-mobile--exact-keys-p request '(op)))
      `((status . "ok") (items . ,(vconcat (arki-mobile--all-items)))))
     ((and (equal op "summary") (arki-mobile--exact-keys-p request '(op)))
      (let ((items (arki-mobile--all-items)))
        `((status . "ok")
          (open . ,(cl-count "TODO" items :key (lambda (item) (arki-store--get 'state item)) :test #'equal))
          (done . ,(cl-count "DONE" items :key (lambda (item) (arki-store--get 'state item)) :test #'equal)))))
     ((and (equal op "widget") (arki-mobile--exact-keys-p request '(op)))
      (let* ((open-items (cl-remove-if-not
                          (lambda (item) (equal (arki-store--get 'state item) "TODO"))
                          (arki-mobile--all-items)))
             (items (cl-subseq open-items 0 (min 5 (length open-items)))))
        `((status . "ok") (items . ,(vconcat items)))))
     ((and (equal op "search") (arki-mobile--exact-keys-p request '(op query))
           (let ((query (arki-store--get 'query request)))
             (and (stringp query) (not (string-empty-p query)) (<= (length query) 160)
                  (not (string-match-p "[\11-\15\0-\37\177-\237]" query)))))
      (let ((query (downcase (arki-store--get 'query request))))
        `((status . "ok")
          (items . ,(vconcat (cl-remove-if-not
                              (lambda (item)
                                (string-match-p (regexp-quote query)
                                                (downcase (arki-store--get 'title item))))
                              (arki-mobile--all-items)))))))
     ((and (equal op "capture") (arki-mobile--exact-keys-p request '(op title id)))
      (arki-mobile--capture (arki-store--get 'title request) (arki-store--get 'id request)))
     (t (arki-mobile--status "invalid")))))

(provide 'arki-mobile)
;;; arki-mobile.el ends here
