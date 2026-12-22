""" Runs verify_edge of the Formalizer on every question of a dataset and prints its scores.

Run it from the root of the repository:

	python -m evaluation.verify_edge.run [dataset] [--decider NAME] [--threshold T] [-v]

The dataset is "cases" unless "hard_cases" is given (see cases.py). The Decider is one of:

- "laya": VerifyEdgeLayaDecider with the model convaiinnovations/laya (it needs `pip install laya`),
- "laya/<subfolder>": the same with the checkpoint of that model in the subfolder (e.g., "laya/typed-decisions"),
- "laya:<folder>": the same with a local checkpoint,
- "jev": VerifyEdgeJevDecider, with the api key in the environment variable JEV_API_KEY.

Every question is asked, without skipping the ancestors of a stated relation as extract_edges does: it measures the Decider, not
extract_edges (see evaluation/formalizer/run_eval.py for that). The scores (see evaluation/match_node/metrics.py) are the precision,
the recall and the F1 of "stated" at the threshold, the AUC and the best threshold, of all the questions and by relation and by level.
-v lists the questions whose answer is wrong. Nothing is saved.
"""

import argparse, os, sys, time
from typing import List

from mercury.graph.evidence import AgenticGraph, Decider, DeciderState, Formalizer
from mercury.graph.evidence.deciders import VerifyEdgeJevDecider, VerifyEdgeLayaDecider

from evaluation.match_node import metrics
from evaluation.verify_edge import cases


THRESHOLD = 0.5
LAYA	  = 'convaiinnovations/laya'
JEV_URL	  = 'https://api.typesafe.ai/v1/systemone'


def create_decider(name: str, threshold: float) -> Decider:
	""" Returns the Decider of a name (see above) with a threshold. """

	if name == 'jev':
		extra_args = {'url': JEV_URL, 'api_key_storage': 'env:JEV_API_KEY', 'threshold': threshold}
		return VerifyEdgeJevDecider('VerifyEdge', extra_args)

	if name.startswith('laya:'):
		folder = os.path.abspath(name[len('laya:'):])
		if not os.path.isdir(folder):
			raise ValueError('The checkpoint "%s" is not a folder.' % folder)

		return VerifyEdgeLayaDecider('VerifyEdge', {'model': folder, 'threshold': threshold})

	model, _, subfolder = name.partition('/')
	if model != 'laya':
		raise ValueError('Unknown Decider "%s": it must be "laya", "laya/<subfolder>", "laya:<folder>" or "jev".' % name)

	extra_args = {'model': LAYA, 'threshold': threshold}
	if subfolder != '':
		extra_args['subfolder'] = subfolder

	return VerifyEdgeLayaDecider('VerifyEdge', extra_args)


def build_formalizer(ontology: AgenticGraph, decider: Decider) -> Formalizer:
	""" Returns a ready Formalizer that uses the ontology and answers verify_edge with the Decider, so that the Decider gets the
	arguments of every question as in the Endpoint, with the definition of the relation. """

	conf	   = {'ontology': 'ontology', 'verify_edge': decider.name}
	formalizer = Formalizer(schema = 'Formalizer', extra_args = conf)
	formalizer.tools['%s/%s' % (formalizer.id.split('/')[0], ontology.id)] = ontology

	decider.pilot(DeciderState.READY.value)
	formalizer.add_tool(decider)
	formalizer.pilot(100)

	return formalizer


def ask(formalizer: Formalizer, question: dict) -> dict:
	""" Returns a question as a pair of metrics.py: its id, its expected answer, the score of the Decider and its meta. The score is
	None if the call failed. """

	try:
		answer = formalizer.verify_edge(question['arguments'])
		score  = answer['score']

	except Exception as e:
		print('%s failed: %s' % (question['question_id'], e))
		score = None

	return {'question_id': question['question_id'], 'gold': question['gold'], 'score': score, 'meta': question['meta']}


def ask_all(formalizer: Formalizer, questions: List[dict]) -> List[dict]:
	""" Returns every question asked, as a pair of metrics.py. """

	pairs = []
	for question in questions:
		pair = ask(formalizer, question)
		pairs.append(pair)

	return pairs


HEADER = '%-22s %9s %6s %9s %7s %6s %6s'
TITLES = ('questions', 'right', 'precision', 'recall', 'F1', 'AUC')


def number(value, width: int) -> str:
	""" Returns a score with two decimals, or "-" if there is none, right-aligned in a width. """

	text = '-' if value is None else '%.2f' % value

	return text.rjust(width)


def score_line(label: str, scores: dict) -> str:
	""" Returns the line of a table for the scores of some questions ("-" for those they do not have, e.g., the AUC of questions that
	are all negative). """

	values = [number(scores.get('precision'), 9), number(scores.get('recall'), 7), number(scores.get('f1'), 6),
			  number(scores.get('auc'), 6)]

	return '%-22s %9d %6d ' % (label, scores['pairs'], scores['right']) + ' '.join(values)


def print_scores(dataset: dict, decider_name: str, threshold: float, pairs: List[dict]) -> None:
	""" Prints the scores of the questions by every field of the breakdown and of all of them, and the best threshold. """

	positives = 0
	for pair in pairs:
		positives += pair['gold']

	print('Decider %s, threshold %s, dataset %s: %d questions (%d positive, %d negative), %d left out.' % (decider_name, threshold,
		  dataset['name'], len(pairs), positives, len(pairs) - positives, dataset['left_out']))

	for field in cases.BREAKDOWNS:
		by_value = metrics.breakdown(pairs, field, threshold)
		print('\n' + HEADER % ((field,) + TITLES))
		for value in sorted(by_value):
			print(score_line(value, by_value[value]))

	overall = metrics.scores_of(pairs, threshold)
	print('\n' + HEADER % (('',) + TITLES))
	print(score_line('all', overall))

	best_threshold, best_f1 = metrics.best_threshold(pairs)
	print('\nbest threshold %.3f (F1 %.2f)' % (best_threshold, best_f1))


def print_errors(questions: List[dict], pairs: List[dict], threshold: float) -> None:
	""" Prints the questions whose answer is wrong: missed (a positive not stated) or wrong (a negative stated). """

	by_id = {}
	for question in questions:
		by_id[question['question_id']] = question

	print('\nErrors:')
	for pair in pairs:
		stated = pair['score'] >= threshold
		if stated == pair['gold']:
			continue

		kind	  = 'missed' if pair['gold'] else 'wrong '
		arguments = by_id[pair['question_id']]['arguments']
		print('%-8s %s %-45s %-16s %-45s score %.3f' % (pair['question_id'], kind, arguments['src']['id'], arguments['relation'],
			  arguments['dst']['id'], pair['score']))


def parse_args() -> argparse.Namespace:
	parser = argparse.ArgumentParser(description = 'Runs verify_edge on a dataset and prints its scores.')
	parser.add_argument('dataset', nargs = '?', default = 'cases', help = 'the dataset: %s' % ', '.join(cases.CASES))
	parser.add_argument('--decider', default = 'laya', help = 'laya, laya/<subfolder>, laya:<folder> or jev')
	parser.add_argument('--threshold', type = float, default = THRESHOLD, help = 'the threshold of "stated"')
	parser.add_argument('-v', action = 'store_true', help = 'list the questions whose answer is wrong')

	return parser.parse_args()


def main() -> int:
	args	= parse_args()
	dataset = cases.load(args.dataset)
	decider = create_decider(args.decider, args.threshold)

	formalizer = build_formalizer(dataset['ontology'], decider)
	if decider.meta['state'] != DeciderState.READY.value:
		print('The Decider is not ready (state %d).' % decider.meta['state'])

		return 1

	start	= time.time()
	pairs	= ask_all(formalizer, dataset['questions'])
	seconds = time.time() - start

	answered = metrics.scored(pairs)
	print_scores(dataset, args.decider, args.threshold, answered)
	if args.v:
		print_errors(dataset['questions'], answered, args.threshold)

	print('\n%.1f seconds, %d errors.' % (seconds, len(pairs) - len(answered)))

	return 0


if __name__ == '__main__':
	sys.exit(main())
