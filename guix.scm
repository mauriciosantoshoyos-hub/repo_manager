;;; Build:    guix build -f guix.scm
;;; Develop:  guix shell -D -f guix.scm
;;; Install:  guix package -f guix.scm

(use-modules (guix packages)
             (guix gexp)
             (guix git-download)
             (guix build-system pyproject)
             ((guix licenses) #:prefix license:)
             (gnu packages check)
             (gnu packages python-build)
             (gnu packages qt)
             (gnu packages ssh)
             (gnu packages version-control))

(define here (dirname (current-filename)))

(package
  (name "repo-manager")
  (version "1.0.0")
  (source (local-file here "repo-manager-checkout"
                      #:recursive? #t
                      #:select? (git-predicate here)))
  (build-system pyproject-build-system)
  (arguments
   (list
    ;; The window tests need pytest-qt and a display; the build sandbox has neither.
    #:test-flags #~(list "--ignore=tests/test_window.py")
    #:phases
    #~(modify-phases %standard-phases
        (add-after 'install 'install-desktop-file
          (lambda _
            (install-file "repo-manager.desktop"
                          (string-append #$output "/share/applications"))
            (install-file "repo_manager/repo-manager.svg"
                          (string-append #$output "/share/icons/hicolor/scalable/apps"))))
        (add-after 'wrap 'find-git
          (lambda _
            ;; A suffix, so the git and ssh you already use are preferred.
            (wrap-program (string-append #$output "/bin/repo-manager")
              `("PATH" suffix
                (,(string-append #$(this-package-input "git") "/bin")
                 ,(string-append #$(this-package-input "openssh") "/bin")))))))))
  (inputs (list git openssh))
  (propagated-inputs (list python-pyside-6))
  (native-inputs (list python-setuptools python-wheel python-pytest))
  (home-page "https://github.com/mauriciosantoshoyos-hub/repo_manager")
  (synopsis "See and sync every git repo in a folder")
  (description "Repo Manager finds the git repos in a folder, shows the state of each
one and its remotes with colored lights, and pulls, merges and pushes them together.")
  ;; No license chosen yet by the repository owner; change when one is.
  (license license:expat))
