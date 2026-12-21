# Tests

Run `.venv/bin/python -m unittest discover -s tests -v` from the project root after installation.

Tests create synthetic images in temporary directories and verify image geometry, configuration, reports, and actual filesystem effects. They never use your configured collection. Interruption tests simulate failures before and after file moves to verify recovery behavior.
