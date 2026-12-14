PYTHON ?= python3

.PHONY: test test-all gui-smoke smoke-dist sample bench package clean

test:
	$(PYTHON) -m unittest discover -s tests -v

test-all:
	python3 -m unittest discover -s tests
	/usr/bin/python3 -m unittest discover -s tests
	/usr/bin/python3 tools/gui_smoke.py
	python3 -m hci_analyzer selftest

gui-smoke:
	/usr/bin/python3 tools/gui_smoke.py

sample:
	$(PYTHON) tools/make_samples.py

bench:
	$(PYTHON) tools/bench_index.py --records 1000000

package:
	$(PYTHON) tools/build_dist.py

smoke-dist: package
	$(PYTHON) tools/smoke_dist.py

clean:
	rm -rf dist build .pytest_cache
	find . -name '__pycache__' -type d -prune -exec rm -rf {} +
