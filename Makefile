MAN_SOURCE = src/git_overlay/data/git-overlay.1
PREFIX     ?= /usr/local
MANDIR     ?= $(PREFIX)/share/man/man1

.PHONY: install-man uninstall-man

install-man: $(MAN_SOURCE)
	install -d $(MANDIR)
	install -m 644 $(MAN_SOURCE) $(MANDIR)/git-overlay.1

uninstall-man:
	rm -f $(MANDIR)/git-overlay.1
