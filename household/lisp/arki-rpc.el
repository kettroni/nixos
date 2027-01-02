;;; arki-rpc.el --- Local JSON RPC for Arki -*- lexical-binding: t; -*-

(require 'json)
(require 'arki-store)

(defconst arki-rpc--max-request-bytes (* 4 1024 1024))

(defun arki-rpc--invalid-response ()
  "Return the generic response for an invalid RPC request."
  '((status . "invalid")))

(defun arki-rpc--close-client (process)
  "Close PROCESS if it is still live."
  (when (process-live-p process)
    (delete-process process)))

(defun arki-rpc--timeout-client (process)
  "Close a client that did not send a complete request in time."
  (when (and (process-live-p process)
             (not (process-get process 'arki-rpc-handled)))
    (arki-rpc--close-client process)))

(defun arki-rpc--client-log (_server client _message)
  "Initialize CLIENT state and its request timeout."
  (when (and (processp client) (process-live-p client)
             (not (process-get client 'arki-rpc-timeout)))
    (set-process-coding-system client 'binary 'binary)
    (process-put client 'arki-rpc-input "")
    (process-put client 'arki-rpc-timeout
                 (run-at-time 15 nil #'arki-rpc--timeout-client client))))

(defun arki-rpc--client-filter (handler process chunk)
  "Accumulate binary CHUNK for PROCESS and pass one newline JSON request to HANDLER."
  (unless (process-get process 'arki-rpc-handled)
    (let ((input (concat (or (process-get process 'arki-rpc-input) "") chunk)))
      (process-put process 'arki-rpc-input input)
      (if (> (string-bytes input) arki-rpc--max-request-bytes)
          (progn
            (process-put process 'arki-rpc-handled t)
            (when (timerp (process-get process 'arki-rpc-timeout))
              (cancel-timer (process-get process 'arki-rpc-timeout)))
            (condition-case nil
                (progn
                  (process-send-string process
                                       (concat (json-serialize
                                                (arki-rpc--invalid-response)) "\n"))
                  (process-send-eof process))
              (error nil)))
        (let ((newline (string-match "\n" input)))
          (when newline
            (process-put process 'arki-rpc-handled t)
            (when (timerp (process-get process 'arki-rpc-timeout))
              (cancel-timer (process-get process 'arki-rpc-timeout)))
            (let ((response
                   (condition-case nil
                       (let* ((text (decode-coding-string
                                     (substring input 0 newline) 'utf-8 t))
                              (request (json-parse-string text :object-type 'alist)))
                         (funcall handler request))
                     (error (arki-rpc--invalid-response))
                     (quit (arki-rpc--invalid-response)))))
              (condition-case nil
                  (progn
                    (process-send-string
                     process
                     (encode-coding-string
                      (concat (json-serialize response) "\n") 'utf-8 t))
                    (process-send-eof process))
                (error (arki-rpc--close-client process))))))))))

(defun arki-rpc--socket-active-p (path)
  "Return non-nil if PATH accepts a local connection."
  (condition-case nil
      (let ((probe (make-network-process :name "arki-rpc-socket-probe"
                                         :family 'local :service path
                                         :coding 'binary :noquery t)))
        (unwind-protect t
          (when (process-live-p probe) (delete-process probe))))
    (file-error nil)
    (error nil)))

(defun arki-rpc-start (path &optional handler)
  "Start an Arki local JSON RPC server at PATH using HANDLER.
HANDLER defaults to `arki-store-request'."
  (when (or (file-symlink-p path)
            (and (file-exists-p path) (file-regular-p path)))
    (error "Refusing non-socket RPC path"))
  (when (and (file-exists-p path) (arki-rpc--socket-active-p path))
    (error "RPC socket is already active"))
  (when (file-exists-p path)
    (delete-file path))
  (let ((server (make-network-process
                 :name "arki-rpc-server" :family 'local :server t
                 :service path :coding 'binary :noquery t
                 :log #'arki-rpc--client-log
                 :filter (apply-partially #'arki-rpc--client-filter
                                          (or handler #'arki-store-request)))))
    (set-file-modes path #o660)
    server))

(provide 'arki-rpc)
;;; arki-rpc.el ends here
