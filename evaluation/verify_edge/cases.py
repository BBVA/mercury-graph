""" The datasets of verify_edge: the questions built from the cases of the Formalizer (evaluation/formalizer/).

For every case, the entities with an id are grouped by id, with all their mentions in order and once (e.g., "Aurora Drone" and "it"
are one node). Every ordered pair of different ids is asked about every possible relation of the ontology: those whose src and dst are
the types of the pair or ancestors of them. A question is:

- positive if (src, relation, dst) is an expected edge of the case,
- left out if its relation is an ancestor of a positive relation of the same pair (in N32, Priya works_on|leads the Aurora Drone, so
  "Priya works_on it" is implied: a yes is not wrong, and a no would not be either),
- negative otherwise.

Every question has the "case", the "relation" and the "level" in its "meta": "general" if another possible relation of the pair
descends from it (e.g., works_on, when works_on|leads is possible), and "specific" otherwise.

The dataset is built here, without the helpers of the Formalizer, so that it does not depend on the code it evaluates.
"""

from typing import Dict, List

from mercury.graph.evidence import AgenticGraph
from evaluation.formalizer.check_cases import Case, load_context, load_dataset


CASES	   = ('cases', 'hard_cases')
BREAKDOWNS = ['relation', 'level']


def load(name: str) -> dict:
	""" Returns the dataset of a name (one of CASES): its 'name', its 'ontology' (a ready AgenticGraph), its 'questions' (the positive
	and the negative ones) and how many were 'left_out'. """

	if name not in CASES:
		raise ValueError('Unknown dataset "%s": it must be one of %s.' % (name, ', '.join(CASES)))

	dataset		= load_dataset(name + '.json')
	ontology, _ = load_context(dataset['context'])
	relations	= relations_of(ontology)

	questions = []
	left_out  = 0
	for case in dataset['cases']:
		for question in questions_of(case, relations):
			if question['label'] == 'left out':
				left_out += 1
				continue

			questions.append(question)

	return {'name': name, 'ontology': ontology, 'questions': questions, 'left_out': left_out}


def relations_of(ontology: AgenticGraph) -> List[dict]:
	""" Returns the relations of the ontology as {'id', 'src', 'dst'}, in the order of its graph. """

	relations = []
	for src, dst, index in ontology._graph.networkx.edges(keys = True):
		relations.append({'id': index, 'src': src, 'dst': dst})

	return relations


def grouped_nodes(case: Case) -> Dict[str, List[str]]:
	""" Returns {id: mentions} of the entities of a case with an id, in the order of the entities and without repeating a mention. """

	grouped = {}
	for entity in case['entities']:
		if entity['id'] is None:
			continue

		mentions = grouped.setdefault(entity['id'], [])
		if entity['mention'] not in mentions:
			mentions.append(entity['mention'])

	return grouped


def possible_relations(src_id: str, dst_id: str, relations: List[dict]) -> List[dict]:
	""" Returns the relations whose src and dst are the types of the nodes src_id and dst_id or ancestors of them. """

	src_concept = AgenticGraph.parent_of(src_id)
	dst_concept = AgenticGraph.parent_of(dst_id)

	possible = []
	for relation in relations:
		src_fits = AgenticGraph.descends_from(src_concept, relation['src'])
		dst_fits = AgenticGraph.descends_from(dst_concept, relation['dst'])
		if src_fits and dst_fits:
			possible.append(relation)

	return possible


def is_ancestor_of_any(relation_id: str, others: List[str]) -> bool:
	""" Returns True if the relation is an ancestor of any of the others (not itself). """

	for other in others:
		if other != relation_id and AgenticGraph.descends_from(other, relation_id):
			return True

	return False


def questions_of(case: Case, relations: List[dict]) -> List[dict]:
	""" Returns every question of a case, labelled "positive", "negative" or "left out", with an id of the case and its position (e.g.,
	"N32#2"). """

	grouped	 = grouped_nodes(case)
	expected = set()
	for edge in case['edges']:
		expected.add((edge['src'], edge['relation'], edge['dst']))

	questions = []
	for src_id in grouped:
		questions += questions_from(case, grouped, src_id, relations, expected)

	for position, question in enumerate(questions):
		question['question_id'] = '%s#%d' % (case['id'], position)

	return questions


def questions_from(case: Case, grouped: Dict[str, List[str]], src_id: str, relations: List[dict], expected: set) -> List[dict]:
	""" Returns the questions of the pairs of a case from one id to every other id. """

	questions = []
	for dst_id in grouped:
		if dst_id == src_id:
			continue

		pair	   = {'src': {'id': src_id, 'mentions': grouped[src_id]}, 'dst': {'id': dst_id, 'mentions': grouped[dst_id]}}
		questions += pair_questions(case, pair, relations, expected)

	return questions


def pair_questions(case: Case, pair: dict, relations: List[dict], expected: set) -> List[dict]:
	""" Returns the questions of a pair of a case, one for every possible relation. """

	src_id		 = pair['src']['id']
	dst_id		 = pair['dst']['id']
	possible	 = possible_relations(src_id, dst_id, relations)
	possible_ids = [relation['id'] for relation in possible]

	positives = []
	for index in possible_ids:
		if (src_id, index, dst_id) in expected:
			positives.append(index)

	questions = []
	for index in possible_ids:
		label	 = label_of(index, positives)
		question = question_of(case, pair, index, label, possible_ids)
		questions.append(question)

	return questions


def label_of(relation_id: str, positives: List[str]) -> str:
	""" Returns the label of a question of a pair: "positive", "left out" (an ancestor of a positive) or "negative". """

	if relation_id in positives:
		return 'positive'

	if is_ancestor_of_any(relation_id, positives):
		return 'left out'

	return 'negative'


def question_of(case: Case, pair: dict, relation_id: str, label: str, possible_ids: List[str]) -> dict:
	""" Returns a question of a case: the arguments of verify_edge, its label, the expected answer and its meta. """

	arguments = {'text': case['text'], 'src': pair['src'], 'relation': relation_id, 'dst': pair['dst']}

	general = is_ancestor_of_any(relation_id, possible_ids)
	level	= 'general' if general else 'specific'
	meta	= {'case': case['id'], 'relation': relation_id, 'level': level}

	return {'label': label, 'gold': label == 'positive', 'arguments': arguments, 'meta': meta}
