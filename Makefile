.PHONY: corpus oracle score demo traces viewer test
corpus: ; uv run python -m data.generator.build
oracle: ; @if [ -d data/x12 ] || [ -d tests/fixtures/x12 ]; then uv run pytest -q -m oracle; else echo "make oracle: placeholder until E1.6 adds fixtures"; fi
score:  ; @if [ -f scoring/run.py ]; then TRIAGE_MODE=replay uv run python -m scoring.run --mode replay; else echo "make score: placeholder until E5.2 adds scoring/run.py"; fi
demo:   ; uv sync && TRIAGE_MODE=replay uv run triage demo
traces: ; TRIAGE_MODE=replay uv run triage trace
viewer: ; uv run python -m viewer.build && uv run python -m http.server 8000 -d viewer -b 127.0.0.1
test:   ; uv run pytest -q
