IMAGE ?= yubi-bond-engine:1.0.0

.PHONY: run build test local-test local-run bench clean

run: build            ## one command: build + run everything end-to-end in Docker
	docker run --rm $(IMAGE)

build:
	docker build -t $(IMAGE) .

test: build
	docker run --rm $(IMAGE) python -m pytest -q

local-test:           ## without Docker (needs: pip install -r requirements-dev.txt)
	PYTHONPATH=src python -m pytest -q

local-run:
	PYTHONPATH=src sh scripts/run_all.sh

bench:
	PYTHONPATH=src python -m bondengine bench

clean:
	rm -rf out .pytest_cache .hypothesis
