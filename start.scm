#!/usr/bin/env -S guile --no-auto-compile -s
!#
;;; start.scm: get the latest Repo Manager, build it with Guix, start it.
;;;
;;;   ./start.scm [folder-to-scan]     or     guile start.scm [folder-to-scan]
;;;
;;; 1. Finds the repo_manager checkout: $REPO_MANAGER_DIR, else the checkout
;;;    this script sits in, else ~/src/repo_manager.
;;; 2. Clones it when missing, or pulls the latest main when present.
;;; 3. Builds the app with `guix build -f guix.scm`
;;;    (Guix only rebuilds when the code changed, and runs the tests).
;;; 4. Starts the built app, passing on the folder. If the build fails, it runs
;;;    the source files in a `guix shell` instead.

(use-modules (ice-9 popen)
             (ice-9 rdelim)
             (srfi srfi-1))

(define repo-url "https://github.com/mauriciosantoshoyos-hub/repo_manager.git")
(define app-bin "repo-manager")

(define (say . parts)
  "Print one progress line made of PARTS (strings)."
  (display (string-append "start.scm: " (apply string-append parts) "\n")))

(define (die . parts)
  "Print why the script stopped (PARTS are strings) and exit with status 1."
  (apply say parts)
  (exit 1))

(define (on-path? program)
  "Return the full path of PROGRAM when it is on $PATH, else #f."
  (search-path (parse-path (or (getenv "PATH") "")) program))

(define (run . args)
  "Run the command ARGS (program and its arguments); return #t when it succeeded."
  (zero? (status:exit-val (apply system* args))))

(define (git-command)
  "Return the command prefix for git, borrowing one from Guix when git isn't installed."
  (if (on-path? "git")
      '("git")
      '("guix" "shell" "git" "--" "git")))

(define (inside-checkout)
  "Return the repo root when this script sits in a repo_manager checkout, else #f."
  (let* ((script (canonicalize-path (car (command-line))))
         (root (dirname script)))
    (and (file-exists? (string-append root "/.git"))
         (file-exists? (string-append root "/guix.scm"))
         root)))

(define (checkout-dir)
  "Return where the repo_manager checkout lives or should go."
  (or (getenv "REPO_MANAGER_DIR")
      (inside-checkout)
      (string-append (getenv "HOME") "/src/repo_manager")))

(define (update! dir)
  "Clone the repo into DIR, or pull the latest main into it.
A failed pull (offline, or local edits) is not fatal: the current files are used."
  (let ((git (git-command)))
    (if (file-exists? (string-append dir "/.git"))
        (begin
          (say "Getting the latest version in " dir)
          (unless (apply run (append git (list "-C" dir "pull" "--ff-only" "origin" "main")))
            (say "Could not pull (offline, or local changes); using the files already there.")))
        (begin
          (say "Downloading repo_manager into " dir)
          (run "mkdir" "-p" (dirname dir))
          (unless (apply run (append git (list "clone" repo-url dir)))
            (die "Could not download " repo-url ". Check the network and your GitHub access."))))))

(define (read-lines port)
  "Return every line left on PORT, in order."
  (let loop ((acc '()))
    (let ((line (read-line port)))
      (if (eof-object? line) (reverse acc) (loop (cons line acc))))))

(define (build dir)
  "Build the app from DIR with Guix and return its store path, or #f when that fails.
Build messages go to the terminal; only the store path is read."
  (unless (on-path? "guix")
    (die "guix is not on PATH. This script needs Guix."))
  (say "Building with Guix (the first time takes a while; later runs are quick)")
  (let* ((port (open-pipe* OPEN_READ "guix" "build" "-f"
                           (string-append dir "/guix.scm")))
         (lines (filter (lambda (l) (string-prefix? "/gnu/store/" l)) (read-lines port)))
         (status (close-pipe port)))
    (if (and (zero? (status:exit-val status)) (pair? lines))
        (last lines)
        #f)))

(define (start! store args)
  "Replace this process with the app built at STORE, passing ARGS on."
  (let ((bin (string-append store "/bin/" app-bin)))
    (unless (file-exists? bin)
      (die "The build finished but " bin " is missing."))
    (say "Starting Repo Manager")
    (apply execl bin bin args)))

(define (start-from-source! dir args)
  "Replace this process with the app run straight from DIR's files, passing ARGS on."
  (say "The build failed (see above); starting from the source files instead")
  (setenv "PYTHONPATH" dir)
  (apply execlp "guix" "guix" "shell" "python" "python-pyside-6" "git" "openssh" "--"
          "python3" "-m" "repo_manager" args))

(let ((dir (checkout-dir)))
  (update! dir)
  (let ((store (build dir))
        (args (cdr (command-line))))
    (if store
        (start! store args)
        (start-from-source! dir args))))
