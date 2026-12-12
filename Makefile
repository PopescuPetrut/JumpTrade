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

.PHONY: all build test run artefacts zip clean

all: build

build:
	bazel build //...

test:
	bazel test //observer:sched_test
	uv run pytest -q

run:
	./build_and_run.sh

# Snapshot of the committed results (git-tracked files only, so scratch
# recordings in results/checks/ are left out; their evidence is in
# results/bonus/).
artefacts:
	rm -rf artefacts/results
	mkdir -p artefacts
	git ls-files -z -- results | xargs -0 cp --parents -t artefacts

zip: artefacts
	@git diff --quiet HEAD -- . ':(exclude)artefacts' || \
		echo "warning: uncommitted changes are included in the archive"
	rm -rf $(STAGE) $(ZIP)
	mkdir -p $(STAGE)
	git ls-files -z | xargs -0 cp --parents -t $(STAGE)
	cp -r artefacts $(STAGE)/
	echo "$$(git rev-parse HEAD)$$(git diff --quiet HEAD -- . ':(exclude)results' ':(exclude)artefacts' || echo -dirty)" > $(STAGE)/REVISION
	cd $(DIST) && zip -qr $(NAME).zip $(NAME)
	rm -rf $(STAGE)
	@unzip -l $(ZIP) | tail -1
	@echo "written $(ZIP)"

clean:
	rm -rf $(DIST) artefacts
