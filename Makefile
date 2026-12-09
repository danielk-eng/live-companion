.PHONY: install run test

install:
	pip install -r requirements-dev.txt

run:
	python -m apps.companion

test:
	python -m pytest tests/ -q
