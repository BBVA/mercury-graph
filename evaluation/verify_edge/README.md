# Evaluation of verify_edge

`verify_edge` decides whether a text states an edge: a relation of the ontology from one node to another (e.g., whether "Noah Kim works
on the Aurora Drone, but Priya Shah leads it." states that Priya Shah `works_on|leads` the Aurora Drone). This evaluation asks a
Decider of `verify_edge` every question of a dataset and scores its answers. It is not part of the unit tests: its scores measure the
model, they do not pass or fail.

- `cases.py`: builds the datasets `cases` and `hard_cases` from the cases of the Formalizer (see [its README](../formalizer/README.md)).
- `run.py`: runs `verify_edge` of the Formalizer with a Decider on every question of a dataset and prints its scores.

Run it from the root of the repository:

```bash
python -m evaluation.verify_edge.run cases -v
python -m evaluation.verify_edge.run hard_cases --decider laya/typed-decisions --threshold 0.4
```

Nothing is saved: every run prints its scores.

## Datasets

The questions of a case are those that `extract_edges` could ask with the expected nodes of the case:

1. The entities with an id are grouped by id, with all their mentions in order and once (e.g., "Aurora Drone" and "it" are one node).
2. Every ordered pair of different ids is asked about every possible relation: those whose `src` and `dst` are the types of the pair
   or ancestors of them.
3. A question is **positive** if its edge is an expected edge of the case, **left out** if its relation is an ancestor of a positive
   relation of the same pair, and **negative** otherwise. In N32, Priya Shah `works_on|leads` the Aurora Drone is positive and
   Priya Shah `works_on` it is left out: leading it implies working on it, so neither a yes nor a no would be wrong.

Unlike `extract_edges`, every question is asked: no question is skipped because a more specific relation of its pair was stated. This
evaluation measures the Decider; `formalizer/run_eval.py` measures the edges of `extract_edges`.

The dataset is built in `cases.py`, not with the helpers of the Formalizer, so that it does not depend on the code it evaluates.

## Deciders

- `laya` (the default): `VerifyEdgeLayaDecider` with the model `convaiinnovations/laya` (it needs `pip install laya`).
- `laya/<subfolder>`: the same with another checkpoint of that model (e.g., `laya/typed-decisions`).
- `laya:<folder>`: the same with a local checkpoint.
- `jev`: `VerifyEdgeJevDecider`, with the api key in the environment variable `JEV_API_KEY`.

The text states the edge if the score reaches the threshold (`--threshold`, 0.5 by default).

## Scores

They are computed with the functions of [`match_node/metrics.py`](../match_node/metrics.py):

- `right`: how many questions get the expected answer,
- `precision`, `recall` and `F1` of the answer `stated`, which depend on the threshold,
- `AUC`: the probability that a positive question gets a higher score than a negative one, whatever the threshold (1 orders every
  question right, 0.5 is chance),
- `best threshold`: the threshold with the highest F1 on these questions, and that F1.

They are given for all the questions and broken down by:

- `relation`: the relation asked,
- `level`: `general` if another possible relation of the pair descends from the one asked (e.g., `works_on`, when `works_on|leads` is
  possible), and `specific` otherwise. It shows whether the Decider tells a relation from a more specific one.

The precision, the recall, the F1 and the AUC are only given when there are both positive and negative questions. `-v` lists the
questions whose answer is wrong: `missed` (a positive not stated) or `wrong` (a negative stated), with their score.
