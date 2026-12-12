# Submission helpers. `make zip` builds dist/jumptrade-pulse.zip with:
#   - the code (every file tracked by git, so no .venv or bazel-* output)
#   - REPORT.md
#   - results/: the submitted results, where the assignment expects them
#   - artefacts/results/: an identical copy that ./run.sh and
#     ./build_and_run.sh never write to, so a rerun cannot overwrite it
#   - build_and_run.sh: compiles and runs everything
NAME     := jumptrade-pulse
DIST     := dist
STAGE    := $(DIST)/$(NAME)
ZIP      := $(DIST)/$(NAME).zip

.PHONY: all build test run zip clean

all: build

build:
	bazel build //...

test:
	bazel test //observer:sched_test
	uv run pytest -q

run:
	./build_and_run.sh

# The archive is built from the last commit (git archive HEAD), never from
# the working tree: a test run of ./run.sh that rewrote a results/ file
# cannot leak into the submission. Uncommitted changes to results/ stop it.
zip:
	@git diff --quiet HEAD -- results || { \
		echo "error: results/ differs from the last commit (a test run?)."; \
		echo "       git checkout -- results   to restore, or commit the new run."; \
		git status --short -- results | head; exit 1; }
	@git diff --quiet HEAD || echo "warning: uncommitted changes are NOT in the archive"
	rm -rf $(STAGE) $(ZIP)
	mkdir -p $(STAGE)/artefacts
	git archive HEAD | tar -x -C $(STAGE)
	git archive HEAD results | tar -x -C $(STAGE)/artefacts
	git rev-parse HEAD > $(STAGE)/REVISION
	cd $(STAGE) && find results -type f -print0 | sort -z | xargs -0 sha256sum > results.sha256
	cd $(STAGE) && python3 -B scripts/campaign_check.py --iovec >/dev/null
	cd $(DIST) && zip -qr $(NAME).zip $(NAME)
	rm -rf $(STAGE)
	@unzip -l $(ZIP) | tail -1
	@echo "written $(ZIP) from commit $$(git rev-parse --short HEAD)"

clean:
	rm -rf $(STAGE) $(ZIP)
