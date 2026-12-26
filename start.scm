#!/usr/bin/env -S guile --no-auto-compile -s
!#
;;; Get the latest Repo Manager and start it:   guile start.scm [folder-to-scan]

(define repo "https://github.com/mauriciosantoshoyos-hub/repo_manager.git")

;; Use the copy this script sits in, or ~/src/repo_manager when the script is on its own.
(define here (dirname (canonicalize-path (car (command-line)))))
(define dir
  (if (file-exists? (string-append here "/repo_manager/__main__.py"))
      here
      (string-append (getenv "HOME") "/src/repo_manager")))

(define (run . command)
  "Run COMMAND and return whether it worked."
  (eqv? 0 (status:exit-val (apply system* command))))

;; Download it the first time, update it after that. Offline, the copy already here is used.
(if (file-exists? dir)
    (run "git" "-C" dir "pull" "--ff-only" "origin" "main")
    (or (run "git" "clone" repo dir) (exit 1)))

;; Guix fetches anything missing, then the app starts.
(setenv "PYTHONPATH" dir)
(apply execlp "guix" "guix" "shell" "python" "python-pyside-6" "git" "openssh" "--"
       "python3" "-m" "repo_manager" (cdr (command-line)))
