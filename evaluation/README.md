# Evaluation 101

This folder contains evaluation scripts and example data for trying out library components while developing them. It is not part of the
library package and is not part of the test suite.

There is no script that runs every evaluation. The folder has three separate evaluations:

- **Formalizer** (`formalizer/`): evaluates finding mentions/types and extracting edges from text.
- **match_node** (`match_node/`): evaluates linking a mention to a known instance.
- **verify_edge** (`verify_edge/`): evaluates deciding whether a text states an edge, question by question.

All of them use `formalizer/cases.json` and `formalizer/hard_cases.json`. They are not unit tests: their scores describe model behavior and do
not pass or fail the test suite.

Run all commands below from the **repository root**.

## Suggested workflow

To check the cases and run both evaluations:

```bash
python evaluation/formalizer/check_cases.py
python evaluation/formalizer/run_eval.py
python -m evaluation.match_node.run cases
python -m evaluation.verify_edge.run cases
```

The first command validates the expected cases against the ontology and known graph. It does not create output required by the other
commands. The evaluation runners are independent; run any one by itself if that is the evaluation you need.

To also evaluate the harder cases with `match_node`, run:

```bash
python -m evaluation.match_node.run hard_cases
```

The `match_node` runner uses the `names` baseline by default. To select a model-based Decider, use `--decider`:

```bash
python -m evaluation.match_node.run cases --decider laya
python -m evaluation.match_node.run cases --decider jev
```

`laya` requires `pip install laya`. `jev` uses the JEV API and requires `JEV_API_KEY` to be set in the environment.

The `verify_edge` runner accepts Laya and JEV Deciders (not the `match_node`-only `names` baseline) and uses Laya by default. Its
command syntax is:

```bash
python -m evaluation.verify_edge.run [dataset] [--decider NAME] [--threshold T] [-v]
```

The dataset is `cases` by default, or `hard_cases`. `NAME` may be `laya`, `jev`, `laya/<subfolder>` or `laya:<folder>`.

For example:

```bash
python -m evaluation.verify_edge.run cases --decider laya
python -m evaluation.verify_edge.run cases --decider jev
python -m evaluation.verify_edge.run hard_cases --decider jev --threshold 0.4 -v
```

For the Formalizer-facing `verify_edge` call, the arguments have this shape:

```python
{
    "text": "...",
    "src": {"id": "...", "mentions": ["..."]},
    "relation": "<ontology relation id>",
    "dst": {"id": "...", "mentions": ["..."]}
}
```

The Formalizer adds the relation definition before passing the question to the Decider. The Decider predicts whether the relation is
stated between the two nodes; `--threshold` sets the score cutoff (0.5 by default).

The Formalizer runner uses the GLiNER2 model for the nodes and the Laya model for the edges (requires `pip install laya`). The project
dependencies must be installed, and the models may be downloaded when first used.

## Scripts and dependencies

| Script | What it does | Input / output dependency |
|---|---|---|
| `formalizer/check_cases.py` | Checks mentions, ids, statuses, and edges in a case file against the template ontology and known graph. | Reads `formalizer/cases.json` by default; no output file. Run after editing cases. |
| `formalizer/run_eval.py` | Runs the Formalizer's node and edge extraction and reports precision, recall, and F1. | Reads the same case data directly; does not need `check_cases.py` output. |
| `match_node/run.py` | Runs the `match_node` Decider against the candidates in a dataset and scores the answers. | Reads `cases` by default or `hard_cases`; saves a `.jsonl` run, a `.metrics.json` file, and updates `match_node/runs/results.jsonl`. |
| `verify_edge/run.py` | Runs the `verify_edge` Decider on every question of a dataset and prints its scores, by relation and by level. | Reads `cases` by default or `hard_cases`; no output file. |
| `match_node/score.py` | Re-scores saved `match_node` runs, optionally with another threshold or breakdown; can list errors or run history. | Requires a `.jsonl` run from `match_node/run.py`, except `--history`, which reads `match_node/runs/results.jsonl`. |

`match_node` and `verify_edge` datasets are generated from the formalizer case files when loaded; `run_eval.py` does not need to be run first. The only
script that consumes another script's output is `match_node/score.py`, which consumes a saved run from `match_node/run.py`.

For example, after running `match_node/run.py`, re-score its output with:

```bash
python -m evaluation.match_node.score evaluation/match_node/runs/<run>.jsonl --threshold 0.45 --errors
python -m evaluation.match_node.score --history
```

The default dataset for the Formalizer scripts is `cases.json`; the default dataset for `match_node.run` and `verify_edge.run` is
`cases`. Use `hard_cases.json` with the Formalizer scripts and `hard_cases` with `match_node.run` and `verify_edge.run` to select the
harder dataset.
