MODULES+=	__init__.py
MODULES+=	cli.py
MODULES+=	credentials.py
MODULES+=	ug.py
MODULES+=	participants.py
MODULES+=	iprange.py iprange.sh
MODULES+=	forms.py
MODULES+=	onedrive.py
MODULES+=	stayawhile.py

EXTRAS+=	restlabb.sh restlabbsetup.sh
EXTRAS+=	stayawhilebookings.sh

.PHONY: all
all: ${MODULES} ${EXTRAS}

__init__.py credentials.py: cli.nw
	${NOTANGLE.py}

funka-extra-time.sh: participants.nw
	${NOTANGLE.sh}

iprange.py: iprange.sh
iprange.sh: iprange.nw
	${NOTANGLE.sh}
	chmod +x $@

restlabb.sh restlabbsetup.sh: forms.nw
	${NOTANGLE.sh}

stayawhilebookings.sh: stayawhile.nw
	${NOTANGLE.sh}
	chmod +x $@

# The wheel ships every src/**/*.sh, so any other .sh here would ship too.
.PHONY: check-scripts
check-scripts:
	@stray="$(filter-out $(filter %.sh,${MODULES} ${EXTRAS}),$(wildcard *.sh))"; \
	if [ -n "$$stray" ]; then \
	  echo "Not built here but would ship in the wheel: $$stray" >&2; \
	  exit 1; \
	fi

.PHONY: clean
clean:
	${RM} -R ${MODULES} __pycache__
	${RM} *.tex
	${RM} funka-extra-time.sh

INCLUDE_MAKEFILES=../../makefiles
include ${INCLUDE_MAKEFILES}/noweb.mk
