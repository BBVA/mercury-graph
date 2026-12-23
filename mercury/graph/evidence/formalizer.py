from copy import deepcopy
from enum import Enum

from .agentic import Agentic, AgenticRunInvalidRequest
from .agentic_graph import AgenticGraph
from .decider import CONTEXT_PARAMETER, Decider, DeciderState


class FormalizerState(Enum):
	""" The `FormalizerState` is an enumeration that defines all possible states of a Formalizer. """

	ERR_DECIDER_INIT	= -2	# Something failed loading the deciders.
	ERR_ONTOLOGY_INIT	= -1	# Something failed loading the ontology.

	INITIAL				=  0	# The initial state of the formalizer.
	ONTOLOGY_LOADED_OK	=  1	# The ontology was loaded successfully.
	DECIDER_LOADED_OK	=  2	# The deciders were loaded successfully.

	READY				=  100	# The formalizer is ready to be queried.


class Formalizer(Agentic):
	""" The Formalizer is the class that takes in natural language and produces structured data in the form of subgraphs.

	## Overview

	### The Formalizer has a double role:

	1. While building the evidence graph from text in corpora, providing nodes and edges for the EvidenceGraph to be merged into a
	coherent structure.
	2. While querying the evidence graph in natural language, identifying nodes and edges in the text of a query verifying matches
	between them and corresponding nodes and edges in the evidence graph.

	### Three layers, each with its own knowledge

	| Layer | What it knows | What it does |
	|---|---|---|
	| The caller (an Agent or the EvidenceGraph) | nothing of the ontology | asks in ontology terms: "extract the nodes of a text" |
	| The Formalizer | the ontology, but not the instances that exist | completes the question with types, relations and definitions |
	| A [`Decider`][mercury.graph.evidence.Decider] | nothing | answers a [`Question`][mercury.graph.evidence.Question] with its model |

	The Formalizer translates: the caller never passes the ontology, and the Decider receives everything it needs in the question. The
	instances that exist are known by the EvidenceGraph.

	This functionality is often called (SIE) Structured Information Extracting.

	## Configuration

	The `extra_args` of a Formalizer are:

	- "description" (optional): exposed in the metadata of the Formalizer. It can be a string or a list of strings.
	- "ontology" (mandatory): the name of the [`AgenticGraph`][mercury.graph.evidence.AgenticGraph] it uses as its ontology.
	- "extract_nodes", "match_node", "verify_edge", "describe_node" and "update_description": the name of the Decider that answers
	each question. A question that is missing or null is not offered. `extract_edges` is offered with `verify_edge`, whose Decider answers
	its questions.
	- "max_description_length" (optional): the maximum description length in characters (500 by default).

	The ontology and the Deciders must also be in its "tools", so that the Endpoint provides them with `add_tool()`.

	## Piloting

	1. It finds its ontology among its tools and validates it: every type of entity and relationship has its parent defined, and every
	relationship connects the types of its parent or descendants of them. If anything fails, every problem is logged and it stops in
	the `ERR_ONTOLOGY_INIT` state.
	2. It finds the Decider of every question configured among its tools and checks that it answers that question and is ready. If
	anything fails, every problem is logged and it stops in the `ERR_DECIDER_INIT` state.

	The ontology and the Deciders must be piloted before the Formalizer.

	## Capabilities exposed by the Formalizer

	One for each question configured, and `extract_edges` with `verify_edge`, named after the Formalizer (e.g.,
	`extract_nodes_Formalizer`):

	| Capability | The caller gives | The Decider receives |
	|---|---|---|
	| `extract_nodes` | `text`, optionally `types` (ids) and `context` | `text`, `ontology` (its types) and `context` |
	| `match_node` | `mention` (no `definition`), `node` and optionally `context` | `mention` with `definition`, `node` and `context` |
	| `verify_edge` | `text`, `src`, `relation` (an id), `dst` and optionally `context` | `text`, `src`, `relation` with `definition`, `dst` and `context` |
	| `extract_edges` | `text`, `nodes`, optionally `relations` (ids) and `context` | one `verify_edge` for each pair of nodes and possible relation |
	| `describe_node` | `mention`, `type` (an id), `text` and optionally `context` | `mention`, `type` with its definition, `text`, maximum length and `context` |
	| `update_description` | `description`, `mention`, `type` (an id), `text` and optionally `context` | `description`, `mention`, `type` with its definition, `text`, maximum length and `context` |

	The ontology definitions are added to the relevant questions: types for `extract_nodes`, mention type for `match_node` and `describe_node`,
	and the relation for `verify_edge`. `types` and `relations` restrict the question to some ids of the ontology; by default, all of them
	are used. The answers are those of the Decider, except for `extract_edges`, which the Formalizer builds by asking `verify_edge`:

	1. The nodes are grouped by id, with all their mentions in order (e.g., "Ada" and "She" are one node).
	2. Every ordered pair of different ids is considered, in the order of the nodes.
	3. The possible relations of a pair are those whose `src` and `dst` are the types of its nodes or ancestors of them, from the most
	specific to the most general (by the number of levels of their id). Pairs without any are skipped.
	4. Each possible relation is asked to the Decider of `verify_edge`, except the ancestors of a relation already stated for the pair
	(if `works_at|teaches_at` is stated, `works_at` is not asked).
	5. Every stated relation is an edge, with the score as its confidence. The arguments are validated, including the required fields of the objects
	they contain and the ids of the nodes of `extract_edges` and `verify_edge` (a type of the ontology, "|" and a name). The `mentions` of
	the ends of `verify_edge` must be a list of at least one text, and their types must be those of its relation or descendants of them.
	`describe_node` and `update_description` receive the type definition and the shared maximum description length. If anything is wrong,
	every problem is logged and the answer is None.

	## Types and concepts

	A type of the ontology (of entity or of relationship) is called a *concept* in the code of the Formalizer and a *type* in its
	capabilities.

	## Known Limitations

	The functionality is still very exploratory and minimalistic. In general, the whole system is very early-stage, released for
	developer use and experimentation. The best way of formalizing entities and relationships from text is still to be determined. It
	requires a functioning architecture to experiment, and that is what we are to-some-extent providing with this early-stage
	implementation.

	Args:
		schema (str): a schema (a unique name) to use for the Formalizer's ID.
		extra_args (dict): the configuration for the Formalizer.
		endpoint (Agentic): an optional Endpoint. It becomes part of the Formalizer's ID and is available via `self.endpoint`. If not
			provided, the Formalizer becomes its own Endpoint.
		logger (list): an optional logger to use for logging events. It must provide an `append()` method to add new events.
	"""

	QUESTION_KEYS = ['extract_nodes', 'match_node', 'verify_edge', 'describe_node', 'update_description']	# The keys of the configuration, in the order of Question.

	ARGUMENT_TYPES = {'string': str, 'array': list, 'object': dict, 'number': (int, float)}	# The Python type of every JSON type.

	FUNCTIONS = {
		'extract_nodes': {
			'type': 'function',
			'function': {
				'name': 'extract_nodes_%s',
				'description': 'Identify the mentions of the types of the ontology in a text.',
				'parameters': {
					'type': 'object',
					'properties': {
						'text': {
							'type': 'string',
							'description': 'Text from which to identify nodes.'
						},
						'types': {
							'type': 'array',
							'items': {
								'type': 'string'
							},
							'description': 'Optional ids of the types of the ontology to look for (e.g., "person|teacher"). All by default.'
						},
						'context': CONTEXT_PARAMETER
					},
					'required': ['text']
				},
				'returns': {
					'type': 'array',
					'items': {
						'type': 'object',
						'description': 'One node per mention, with "mention" (the text as it appears), "type" and "confidence".'
					}
				}
			}
		},
		'match_node': {
			'type': 'function',
			'function': {
				'name': 'match_node_%s',
				'description': 'Decide whether a mention is a known instance (a node, as a "type|name" id).',
				'parameters': {
					'type': 'object',
					'properties': {
						'mention': {
							'type': 'object',
							'description': 'A mention: "mention" (the text as it appears), "type" (a type of the ontology) and optionally '
										   '"texts", a list of texts where it was found.',
							'required': ['mention', 'type']
						},
						'node': {
							'type': 'object',
							'description': 'A known instance: "id", "description" and optionally "names", its other names.',
							'required': ['id', 'description']
						},
						'context': CONTEXT_PARAMETER
					},
					'required': ['mention', 'node']
				},
				'returns': {
					'type': 'object',
					'description': '"score" (0..1), how likely the mention is the known instance, and "same", whether it is.'
				}
			}
		},
		'describe_node': {
			'type': 'function',
			'function': {
				'name': 'describe_node_%s',
				'description': 'Write a description of a node from a mention and the text that mentions it.',
				'parameters': {
					'type': 'object',
					'properties': {
						'mention': {
							'type': 'string',
							'description': 'The mention of the node as it appears in the text.'
						},
						'type': {
							'type': 'string',
							'description': 'The id of a type of the ontology (e.g., "person|teacher").'
						},
						'text': {
							'type': 'string',
							'description': 'The paragraph that mentions the node.'
						},
						'context': CONTEXT_PARAMETER
					},
					'required': ['mention', 'type', 'text']
				},
				'returns': {
					'type': 'string',
					'description': 'A concise description of the node, based only on facts in the text.'
				}
			}
		},
		'update_description': {
			'type': 'function',
			'function': {
				'name': 'update_description_%s',
				'description': 'Update a node description with facts from a new paragraph.',
				'parameters': {
					'type': 'object',
					'properties': {
						'description': {
							'type': 'string',
							'description': 'The current description of the node.'
						},
						'mention': {
							'type': 'string',
							'description': 'The mention of the node as it appears in the text.'
						},
						'type': {
							'type': 'string',
							'description': 'The id of a type of the ontology (e.g., "person|teacher").'
						},
						'text': {
							'type': 'string',
							'description': 'The new paragraph that mentions the node.'
						},
						'context': CONTEXT_PARAMETER
					},
					'required': ['description', 'mention', 'type', 'text']
				},
				'returns': {
					'type': 'string',
					'description': 'The updated node description, based only on facts in the current description and the new text.'
				}
			}
		},
		'extract_edges': {
			'type': 'function',
			'function': {
				'name': 'extract_edges_%s',
				'description': 'Identify the edges of the relations of the ontology between the nodes of a text.',
				'parameters': {
					'type': 'object',
					'properties': {
						'text': {
							'type': 'string',
							'description': 'Text from which to identify edges.'
						},
						'nodes': {
							'type': 'array',
							'items': {
								'type': 'object',
								'required': ['mention', 'id']
							},
							'description': 'The nodes of the text, with "mention" and "id". The id of a node is the type extract_nodes gave it, '
										   'exactly as it is, "|" and its name (e.g., "organization|club|Chess Club").'
						},
						'relations': {
							'type': 'array',
							'items': {
								'type': 'string'
							},
							'description': 'Optional ids of the relations of the ontology to look for (e.g., "teaches_at"). All by default.'
						},
						'context': CONTEXT_PARAMETER
					},
					'required': ['text', 'nodes']
				},
				'returns': {
					'type': 'array',
					'items': {
						'type': 'object',
						'description': 'One edge with "src", "relation", "dst" (ids) and "confidence".'
					}
				}
			}
		},
		'verify_edge': {
			'type': 'function',
			'function': {
				'name': 'verify_edge_%s',
				'description': 'Decide whether a text states an edge: a relation of the ontology from one node to another.',
				'parameters': {
					'type': 'object',
					'properties': {
						'text': {
							'type': 'string',
							'description': 'The text that may state the edge.'
						},
						'src': {
							'type': 'object',
							'description': 'The node at the start of the edge: "id" (e.g., "person|teacher|Elena Ruiz") and "mentions", every '
										   'mention of it in the text.',
							'required': ['id', 'mentions']
						},
						'relation': {
							'type': 'string',
							'description': 'The id of a relation of the ontology (e.g., "teaches_at").'
						},
						'dst': {
							'type': 'object',
							'description': 'The node at the end of the edge: "id" and "mentions", every mention of it in the text.',
							'required': ['id', 'mentions']
						},
						'context': CONTEXT_PARAMETER
					},
					'required': ['text', 'src', 'relation', 'dst']
				},
				'returns': {
					'type': 'object',
					'description': '"score" (0..1), how likely the text states the edge, and "stated", whether it does.'
				}
			}
		}
	}

	def __init__(self, schema, extra_args, endpoint = None, logger = None):
		super().__init__(my_class = 'formalizer', schema = schema, endpoint = endpoint, logger = logger)

		if schema is None:			# This allows finding out the class name (to link tools) without actually instantiating a full object.
			return

		self.states = FormalizerState

		self.conf = extra_args
		self.name = schema
		self._max_description_length = self.conf.get('max_description_length', 500)

		self._ontology = None
		self._deciders = {}			# {question key: Decider} of the questions configured, once piloted.

		self._meta_ = self._meta()	# Just to make .meta reflect the initial state.


	def _run(self, request):
		""" Runs the Formalizer with the given request.

			(See [`Agentic.run()`][mercury.graph.evidence.Agentic.run].)
		"""
		key = self.call.get(request['name'], None)

		if key is None:
			self.log_error('Formalizer does not have a function named "%s".' % request['name'])
			raise AgenticRunInvalidRequest

		answer = self._answer(key, request['arguments'])
		ret	   = {'finish_reason': 'stop', 'message': answer}

		return ret


	def _meta(self):
		""" Returns the metadata of the Formalizer.

			(See [`Agentic.meta()`][mercury.graph.evidence.Agentic.meta].)
		"""
		meta = {}
		meta['state'] = FormalizerState.INITIAL.value

		meta['description'] = self.conf.get('description', '')
		if type(meta['description']) is list:
			meta['description'] = '\n'.join(meta['description'])

		meta['capabilities'] = self._capabilities()

		return meta


	def _dry_run(self, request):
		""" Simulates running the Formalizer with the given request.

			(See [`Agentic.dry_run()`][mercury.graph.evidence.Agentic.dry_run].)

		## NOTE:

		The Endpoint takes care of validating the request according to the capabilities exposed by the Formalizer. It is not necessary to
		validate again here and the Endpoint does not forward the dry_run() request to the Formalizer. This method is provided as a
		requirement of the Agentic interface, but it is only used when you use Formalizers directly outside of an Endpoint.
		"""

		return {'status': 0, 'description': 'Valid request.'}


	def pilot(self, intent, just_once = False):
		""" Pilots the Formalizer to a new state based on the given intent: it loads and validates its ontology, then finds its Deciders.

		(See [`Agentic.pilot()`][mercury.graph.evidence.Agentic.pilot].)
		"""

		if self.meta['state'] < 0:
			self.log_error('Formalizer is in error state %d' % self._meta_['state'])

			return

		while self._meta_['state'] < intent:
			if self._meta_['state'] == self.states.INITIAL.value:
				self._meta_['state'] = self._pilot_ontology()

				if self._meta_['state'] < 0 or just_once:
					break

			if self._meta_['state'] == self.states.ONTOLOGY_LOADED_OK.value:
				self._meta_['state'] = self._pilot_deciders()

				if self._meta_['state'] < 0 or just_once:
					break

			if self._meta_['state'] == self.states.DECIDER_LOADED_OK.value:
				self._meta_['state'] = self.states.READY.value

				if just_once:
					break


	def extract_nodes(self, arguments):
		""" Answers `extract_nodes`: every mention of a type of the ontology in a text.

		Args:
			arguments (dict): 'text' (str) and optionally 'types' (list of ids) and 'context' (list).

		Returns:
			(list): One dictionary per mention with 'mention' (the text as it appears), 'type' and 'confidence', or None if the
				Formalizer cannot answer (see `_answer()`).
		"""

		result = self._answer('extract_nodes', arguments)

		return result


	def match_node(self, arguments):
		""" Answers `match_node`: whether a mention is a known instance.

		Args:
			arguments (dict): 'mention' ({'mention', 'type', 'texts'}), 'node' ({'id', 'description', 'names'}) and optionally
				'context' (list).

		Returns:
			(dict): 'score' (0..1) and 'same' (bool), or None if the Formalizer cannot answer (see `_answer()`).
		"""

		result = self._answer('match_node', arguments)

		return result


	def describe_node(self, arguments):
		""" Answers `describe_node`: a description of a node based on its mention and the text that mentions it.

		Args:
			arguments (dict): 'mention' (str), 'type' (an id of the ontology), 'text' (str) and optionally 'context' (list).

		Returns:
			(str): A description of the node, or None if the Formalizer cannot answer (see `_answer()`).
		"""

		result = self._answer('describe_node', arguments)

		return result


	def update_description(self, arguments):
		""" Answers `update_description`: a revised description based on the current description and a new text.

		Args:
			arguments (dict): 'description', 'mention', 'type', 'text' and optionally 'context' (list).

		Returns:
			(str): The updated description, or None if the Formalizer cannot answer (see `_answer()`).
		"""

		result = self._answer('update_description', arguments)

		return result


	def extract_edges(self, arguments):
		""" Answers `extract_edges`: every edge of a relation of the ontology between the nodes of a text, asking the Decider of
		`verify_edge` for every pair of nodes and possible relation, from the most specific relation to the most general and skipping the
		ancestors of a stated one.

		Args:
			arguments (dict): 'text' (str), 'nodes' (list of {'mention', 'id'}) and optionally 'relations' (list of ids) and 'context'
				(list).

		Returns:
			(list): One dictionary per edge with 'src', 'relation', 'dst' (ids) and 'confidence', or None if the Formalizer cannot
				answer (see `_answer()`).
		"""

		result = self._answer('extract_edges', arguments)

		return result


	def verify_edge(self, arguments):
		""" Answers `verify_edge`: whether a text states an edge, a relation of the ontology from one node to another.

		Args:
			arguments (dict): 'text' (str), 'src' and 'dst' ({'id', 'mentions'}), 'relation' (the id of a relation of the ontology)
				and optionally 'context' (list).

		Returns:
			(dict): 'score' (0..1) and 'stated' (bool), or None if the Formalizer cannot answer (see `_answer()`).
		"""

		result = self._answer('verify_edge', arguments)

		return result


	def validate_initial_graph(self, ntx):
		""" Checks that an initial graph of instances (such as the one an EvidenceGraph starts from) matches the ontology of the
		Formalizer and describes every instance.

		The checks are:

		- Every instance is a name under a type of entity of the ontology (e.g., `person|student|Noah Kim` under `person|student`).
		- Every instance has a `description` that is not empty (e.g., "A science teacher at Riverside High School.").
		- Every edge has a `relation` that is a relationship of the ontology, and the types of the instances it connects are the `src`
		and `dst` of that relationship or descendants of them (e.g., a `person|student` can be the `src` of a relationship from
		`person`).

		Args:
			ntx (networkx.MultiDiGraph): the initial graph, with the instances as nodes and their relationships as edges. The ontology
				of the Formalizer must be loaded (it is once the Formalizer is piloted).

		Returns:
			(list): A list of strings, one for each problem found. It is empty if the initial graph is valid.
		"""

		errors	= self._validate_instances(ntx)
		errors += self._check_descriptions(ntx)

		return errors


	def close(self, endpoint_locked):
		""" Closes the Formalizer, persists it to disk and releases any resources it holds.

		(See [`Agentic.close()`][mercury.graph.evidence.Agentic.close].)
		"""

		# There is no state to persist, just freeing resources.
		self._ontology = None
		self._deciders = {}


	def _answer(self, key, arguments):
		""" Returns the answer of the Decider of a question, or None (logging why) if the Formalizer is not ready, does not answer the
		question or the arguments are not those of the question. """

		if self._meta_['state'] != self.states.READY.value:
			self.log_error('Formalizer %s is not ready for %s.' % (self.id, key))

			return None

		decider_key = self._decider_key(key)
		decider		= self._deciders.get(decider_key, None)

		if decider is None:
			self.log_error('Formalizer %s does not answer %s.' % (self.id, key))

			return None

		question, problems = self._question(key, arguments)

		for problem in problems:
			self.log_error('Invalid arguments of %s in Formalizer %s: %s' % (key, self.id, problem))

		if len(problems) > 0:
			return None

		if key == 'extract_edges':
			return self._extract_edges(decider, question)

		answer = self._ask(decider, question)

		return answer


	def _decider_key(self, key):
		""" Returns the key of the Decider that answers a capability: that of `verify_edge` for `extract_edges`, its own for the rest. """

		if key == 'extract_edges':
			return 'verify_edge'

		return key


	def _ask(self, decider, question):
		""" Returns the answer of a Decider to the arguments of its Question. """

		capability = decider.meta['capabilities'][0]['function']['name']
		request	   = {'name': capability, 'arguments': question}
		response   = decider.run(request)

		return response['message']


	def _extract_edges(self, decider, question):
		""" Returns the edges of the pairs of a question of `extract_edges`, in the order of the pairs and of their relations. """

		edges = []
		for pair in question['pairs']:
			edges += self._pair_edges(decider, question, pair)

		return edges


	def _pair_edges(self, decider, question, pair):
		""" Returns the edges of a pair: the possible relations the Decider of `verify_edge` states, without asking the ancestors of a
		relation already stated. """

		edges  = []
		stated = []
		for relation in pair['relations']:
			implied = self._is_ancestor_of_any(relation['id'], stated)
			if implied:
				continue

			verify = self._verify_question(question, pair, relation)
			answer = self._ask(decider, verify)
			if not answer['stated']:
				continue

			stated.append(relation['id'])
			edge = {'src': pair['src']['id'], 'relation': relation['id'], 'dst': pair['dst']['id'], 'confidence': answer['score']}
			edges.append(edge)

		return edges


	def _is_ancestor_of_any(self, index, others):
		""" Returns True if the relation index is an ancestor of any of the others. """

		for other in others:
			if AgenticGraph.descends_from(other, index):
				return True

		return False


	def _verify_question(self, question, pair, relation):
		""" Returns the arguments of `verify_edge` for the Decider that ask whether the text of a question of `extract_edges` states a
		relation between the nodes of a pair. """

		asked  = self._asked_relation(relation)
		verify = {'text': question['text'], 'src': pair['src'], 'relation': asked, 'dst': pair['dst']}
		self._copy_context(question, verify)

		return verify


	def _asked_relation(self, relation):
		""" Returns a relation of the ontology as `verify_edge` asks it: its id and its definition. """

		asked = {'id': relation['id'], 'definition': relation['definition']}

		return asked


	def _question(self, key, arguments):
		""" Returns the arguments of the Question for the Decider and the problems found: those of the arguments or, if they have none,
		those of translating them. """

		problems = self._argument_problems(key, arguments)

		if len(problems) > 0:
			return None, problems

		question, problems = self._translate(key, arguments)

		return question, problems


	def _translate(self, key, arguments):
		""" Returns the arguments of the Question for the Decider, completed with the ontology, and the problems found (an id that is
		not in the ontology). """

		if key == 'extract_nodes':
			return self._translate_extract_nodes(arguments)

		if key == 'extract_edges':
			return self._translate_extract_edges(arguments)

		if key == 'verify_edge':
			return self._translate_verify_edge(arguments)

		if key == 'describe_node' or key == 'update_description':
			return self._translate_description(arguments)

		return self._translate_match_node(arguments)


	def _translate_extract_nodes(self, arguments):
		""" Returns the arguments of `extract_nodes` for the Decider, with the types of the ontology asked for, and the problems found. """

		ids				   = arguments.get('types', None)
		concepts, problems = self._ontology_types(ids)

		question = {'text': arguments['text'], 'ontology': {'types': concepts}}
		self._copy_context(arguments, question)

		return question, problems


	def _translate_extract_edges(self, arguments):
		""" Returns the question of `extract_edges`, its text, its context and the pairs of nodes with their possible relations, and the
		problems found: relations that are not in the ontology and ids of nodes that are not a type of the ontology, "|" and a name. """

		ids					= arguments.get('relations', None)
		relations, problems = self._ontology_relations(ids)
		problems		   += self._node_id_problems(arguments['nodes'])

		if len(problems) > 0:
			return None, problems

		grouped = self._group_by_id(arguments['nodes'])
		ordered = self._most_specific_first(relations)
		pairs	= self._pairs(grouped, ordered)

		question = {'text': arguments['text'], 'pairs': pairs}
		self._copy_context(arguments, question)

		return question, []


	def _group_by_id(self, nodes):
		""" Returns {id: mentions} of the nodes, in the order of the nodes and without repeating a mention of an id. """

		grouped = {}
		for node in nodes:
			mentions = grouped.setdefault(node['id'], [])
			if node['mention'] not in mentions:
				mentions.append(node['mention'])

		return grouped


	def _most_specific_first(self, relations):
		""" Returns the relations sorted from the most levels in their id to the fewest, keeping the order of those with the same. """

		ordered = sorted(relations, key = self._relation_levels, reverse = True)

		return ordered


	def _relation_levels(self, relation):
		""" Returns the number of levels of the id of a relation (e.g., 2 for "works_at|teaches_at"). """

		levels = relation['id'].count('|') + 1

		return levels


	def _pairs(self, grouped, relations):
		""" Returns every ordered pair of different ids with at least one possible relation, as {'src', 'dst', 'relations'}, where src
		and dst are {'id', 'mentions'}. """

		pairs = []
		for src_id in grouped:
			pairs += self._pairs_from(src_id, grouped, relations)

		return pairs


	def _pairs_from(self, src_id, grouped, relations):
		""" Returns the pairs from one id to every other id with at least one possible relation. """

		pairs = []
		for dst_id in grouped:
			if dst_id == src_id:
				continue

			possible = self._possible_relations(src_id, dst_id, relations)
			if len(possible) == 0:
				continue

			src	 = {'id': src_id, 'mentions': grouped[src_id]}
			dst	 = {'id': dst_id, 'mentions': grouped[dst_id]}
			pair = {'src': src, 'dst': dst, 'relations': possible}
			pairs.append(pair)

		return pairs


	def _possible_relations(self, src_id, dst_id, relations):
		""" Returns the relations whose src and dst are the types of the nodes src_id and dst_id or ancestors of them, in their order. """

		src_concept = AgenticGraph.parent_of(src_id)
		dst_concept = AgenticGraph.parent_of(dst_id)

		possible = []
		for relation in relations:
			src_fits = AgenticGraph.descends_from(src_concept, relation['src'])
			dst_fits = AgenticGraph.descends_from(dst_concept, relation['dst'])
			if src_fits and dst_fits:
				possible.append(relation)

		return possible


	def _translate_match_node(self, arguments):
		""" Returns the arguments of `match_node` for the Decider, with the definition of the type of the mention, and the problems
		found. """

		mention = dict(arguments['mention'])
		concept = mention['type']
		ntx		= self._ontology._graph.networkx

		if concept not in ntx.nodes:
			problem = 'Type "%s" of the mention is not in the ontology.' % concept

			return None, [problem]

		definition			  = ntx.nodes[concept].get('definition', None)
		mention['definition'] = self._definition_text(definition)

		question = {'mention': mention, 'node': arguments['node']}
		self._copy_context(arguments, question)

		return question, []


	def _translate_description(self, arguments):
		""" Returns the arguments of a description question, with the type definition and maximum description length. """

		concept = arguments['type']
		ntx = self._ontology._graph.networkx

		if concept not in ntx.nodes:
			problem = 'Type "%s" is not in the ontology.' % concept

			return None, [problem]

		definition = ntx.nodes[concept].get('definition', None)
		type_data = {'id': concept, 'definition': self._definition_text(definition)}
		question = {}

		if 'description' in arguments:
			question['description'] = arguments['description']

		question['mention'] = arguments['mention']
		question['type'] = type_data
		question['text'] = arguments['text']
		question['max_description_length'] = self._max_description_length
		self._copy_context(arguments, question)

		return question, []


	def _translate_verify_edge(self, arguments):
		""" Returns the arguments of `verify_edge` for the Decider, with the definition of the relation, and the problems found: those of
		the relation, of the ends or, if both are valid, of the types of the ends for the relation. """

		relations, problems = self._ontology_relations([arguments['relation']])
		problems		   += self._end_problems('src', arguments['src'])
		problems		   += self._end_problems('dst', arguments['dst'])

		if len(problems) > 0:
			return None, problems

		relation = relations[0]
		for end in ('src', 'dst'):
			problem = self._relation_end_problem(end, arguments[end], relation)
			if problem is not None:
				problems.append(problem)

		if len(problems) > 0:
			return None, problems

		asked	 = self._asked_relation(relation)
		question = {'text': arguments['text'], 'src': arguments['src'], 'relation': asked, 'dst': arguments['dst']}
		self._copy_context(arguments, question)

		return question, []


	def _end_problems(self, label, end):
		""" Returns the problems of an end of `verify_edge`: its id is not a type of the ontology, "|" and a name, or its mentions are not
		a list of at least one text. """

		problems = []

		problem = self._node_id_problem(label, end['id'])
		if problem is not None:
			problems.append(problem)

		problem = self._mentions_problem(label, end['mentions'])
		if problem is not None:
			problems.append(problem)

		return problems


	def _mentions_problem(self, label, mentions):
		""" Returns the problem of the mentions of an end of `verify_edge` that are not a list of at least one text, or None. """

		if not isinstance(mentions, list) or len(mentions) == 0:
			return 'Argument "%s" must have "mentions", a list of at least one text.' % label

		all_texts = all(isinstance(mention, str) for mention in mentions)
		if not all_texts:
			return 'Argument "%s" has a mention that is not a text.' % label

		return None


	def _relation_end_problem(self, end, node, relation):
		""" Returns the problem of the node at an end ('src' or 'dst') whose type is not that end of the relation or a descendant of it,
		or None if it has none. """

		concept	 = AgenticGraph.parent_of(node['id'])
		expected = relation[end]

		if AgenticGraph.descends_from(concept, expected):
			return None

		message = 'Relation "%s" goes from "%s" to "%s": "%s" "%s" is not a "%s".'
		problem = message % (relation['id'], relation['src'], relation['dst'], end, node['id'], expected)

		return problem


	def _node_id_problems(self, nodes):
		""" Returns a problem for every node whose id is not a type of the ontology, "|" and a name (e.g., "person|teacher|Elena Ruiz"). """

		problems = []
		for position, node in enumerate(nodes):
			label	= 'nodes[%d]' % position
			problem = self._node_id_problem(label, node['id'])
			if problem is not None:
				problems.append(problem)

		return problems


	def _node_id_problem(self, label, index):
		""" Returns the problem of the id of a node (in the argument named label) that is not a type of the ontology, "|" and a name, or
		None if it has none. """

		if not isinstance(index, str):
			return 'Argument "%s" has an id that is not a text.' % label

		ntx		= self._ontology._graph.networkx
		concept = AgenticGraph.parent_of(index)

		if concept not in ntx.nodes:
			return 'Argument "%s" has id "%s", which is not a type of the ontology, "|" and a name.' % (label, index)

		return None


	def _copy_context(self, arguments, question):
		""" Copies the context of the arguments, if any, to the question. """

		if 'context' in arguments:
			question['context'] = arguments['context']


	def _ontology_types(self, ids):
		""" Returns the types of the ontology with the given ids (all of them if ids is None), as a list of {'id', 'definition'}, and a
		problem for every id that is not a type of the ontology. """

		ntx = self._ontology._graph.networkx

		if ids is None:
			ids = list(ntx.nodes)

		concepts = []
		problems = []
		for index in ids:
			if index not in ntx.nodes:
				problems.append('Type "%s" is not in the ontology.' % index)
				continue

			definition = ntx.nodes[index].get('definition', None)
			concept	   = {'id': index, 'definition': self._definition_text(definition)}
			concepts.append(concept)

		return concepts, problems


	def _ontology_relations(self, ids):
		""" Returns the relations of the ontology with the given ids (all of them if ids is None), as a list of {'id', 'src', 'dst',
		'definition'}, and a problem for every id that is not a relation of the ontology. """

		ntx		  = self._ontology._graph.networkx
		relations = {}
		for src, dst, index, definition in ntx.edges(keys = True, data = 'definition'):
			relation		 = {'id': index, 'src': src, 'dst': dst, 'definition': self._definition_text(definition)}
			relations[index] = relation

		if ids is None:
			ids = list(relations)

		result	 = []
		problems = []
		for index in ids:
			if index not in relations:
				problems.append('Relation "%s" is not in the ontology.' % index)
				continue

			result.append(relations[index])

		return result, problems


	def _definition_text(self, value):
		""" Returns a definition if it is a text, or an empty string otherwise (missing, or NaN from an empty cell of a .csv file). """

		if isinstance(value, str):
			return value

		return ''


	def _pilot_ontology(self):
		""" Finds and validates the ontology and returns the new state: ONTOLOGY_LOADED_OK or, logging every problem, ERR_ONTOLOGY_INIT. """

		ontology = self._find_ontology()

		if ontology is None:
			return self.states.ERR_ONTOLOGY_INIT.value

		errors = self._validate_ontology(ontology)

		for error in errors:
			self.log_error('Invalid ontology in Formalizer %s: %s' % (self.id, error))

		if len(errors) > 0:
			return self.states.ERR_ONTOLOGY_INIT.value

		self._ontology = ontology

		return self.states.ONTOLOGY_LOADED_OK.value


	def _find_ontology(self):
		""" Returns the AgenticGraph named by "ontology" in the configuration among the tools, or None (logging why) if it is not found. """

		name = self.conf.get('ontology', None)

		if name is None:
			self.log_error('Configuration error: "ontology" is mandatory while piloting Formalizer %s.' % self.id)

			return None

		endpoint_name = self.id.split('/')[0]
		class_name	  = AgenticGraph(schema = None, extra_args = None).id
		key			  = '%s/%s_%s' % (endpoint_name, class_name, name)

		if key not in self.tools:
			self.log_error('Tool with key "%s" not found while piloting Formalizer %s.' % (key, self.id))

			return None

		return self.tools[key]


	def _pilot_deciders(self):
		""" Finds the Deciders and returns the new state: DECIDER_LOADED_OK or, logging every problem, ERR_DECIDER_INIT. """

		if not self._validate_description_length():
			return self.states.ERR_DECIDER_INIT.value

		keys = self._configured_questions()

		if len(keys) == 0:
			self.log_error('Formalizer %s answers no question: configure at least one of %s.' % (self.id, ', '.join(self.QUESTION_KEYS)))

			return self.states.ERR_DECIDER_INIT.value

		deciders = {}
		for key in keys:
			decider = self._find_decider(key)
			if decider is not None:
				deciders[key] = decider

		if len(deciders) < len(keys):
			return self.states.ERR_DECIDER_INIT.value

		self._deciders = deciders

		return self.states.DECIDER_LOADED_OK.value


	def _validate_description_length(self):
		""" Checks the configured maximum description length and logs a problem if it is not a positive integer. """

		length = self._max_description_length
		is_integer = isinstance(length, int) and not isinstance(length, bool)
		is_valid = is_integer and length >= 1

		if not is_valid:
			self.log_error('Formalizer %s: "max_description_length" must be an integer of at least 1, not %r.' % (self.id, length))
			return False

		return True


	def _find_decider(self, key):
		""" Returns the Decider configured for a question among the tools, or None (logging why) if it is not found, it answers another
		question or it is not ready. """

		name	= self.conf[key]
		decider = self._decider_tool(name)

		if decider is None:
			self.log_error('Decider "%s" of %s not found in the tools of Formalizer %s.' % (name, key, self.id))

			return None

		expected = key.upper()
		if decider.question != expected:
			self.log_error('Decider "%s" answers %s, not %s, in Formalizer %s.' % (name, decider.question, expected, self.id))

			return None

		state = decider.meta['state']
		if state != DeciderState.READY.value:
			self.log_error('Decider "%s" of %s is not ready (state %d) in Formalizer %s.' % (name, key, state, self.id))

			return None

		return decider


	def _decider_tool(self, name):
		""" Returns the Decider with a name among the tools, or None if there is none. """

		for tool in self.tools.values():
			if isinstance(tool, Decider) and tool.name == name:
				return tool

		return None


	def _configured_questions(self):
		""" Returns the keys of the questions with a Decider (a key of the configuration that is not null), in the order of Question. """

		keys = []
		for key in self.QUESTION_KEYS:
			name = self.conf.get(key, None)
			if name is not None:
				keys.append(key)

		return keys


	def _offered_questions(self):
		""" Returns the keys of the capabilities offered: those of the questions configured and, right after `verify_edge`,
		`extract_edges`. """

		keys = []
		for key in self._configured_questions():
			keys.append(key)
			if key == 'verify_edge':
				keys.append('extract_edges')

		return keys


	def _capabilities(self):
		""" Returns the capabilities of the Formalizer: those of the questions offered, named after the Formalizer (e.g.,
		`extract_nodes_Formalizer`).

		Returns:
			(list): A list of capabilities, each represented as a dictionary with the following keys:

				- 'type': The type of capability (e.g., 'function').
				- 'function': A dictionary containing details about the function

				The value of 'function' is:

				* 'name': The name of the function.
				* 'description': A brief description of what the function does.
				* 'parameters': A dictionary with 'type', 'properties', and 'required'
				* 'returns': A dictionary with 'type' and 'items'
		"""

		self.call = {}

		capabilities = []
		for key in self._offered_questions():
			capability = deepcopy(self.FUNCTIONS[key])
			name	   = capability['function']['name'] % self.name
			capability['function']['name'] = name

			self.call[name] = key
			capabilities.append(capability)

		return capabilities


	def _argument_problems(self, key, arguments):
		""" Returns the problems of the arguments of a question: a required one is missing, one is unknown or one has another type. """

		if type(arguments) is not dict:
			return ['The arguments must be a dictionary.']

		parameters = self.FUNCTIONS[key]['function']['parameters']
		properties = parameters['properties']

		problems = []
		for name in parameters['required']:
			if name not in arguments:
				problems.append('Missing argument "%s".' % name)

		for name, value in arguments.items():
			problem = self._argument_problem(name, value, properties)
			if problem is not None:
				problems.append(problem)
				continue

			problems += self._field_problems(name, value, properties[name])

		return problems


	def _argument_problem(self, name, value, properties):
		""" Returns the problem of one argument (unknown or of another type than its property), or None if it has none. """

		parameter = properties.get(name, None)

		if parameter is None:
			return 'Unknown argument "%s".' % name

		expected = self.ARGUMENT_TYPES[parameter['type']]

		if not isinstance(value, expected):
			return 'Argument "%s" must be of type %s.' % (name, parameter['type'])

		return None


	def _field_problems(self, name, value, parameter):
		""" Returns the problems of the fields of an argument of the right type: a required field missing from an object, or from an
		object in an array (e.g., the "mention" of the argument 'mention' of `match_node`), or an item of another type. """

		if parameter['type'] == 'object':
			required = parameter.get('required', [])
			problems = self._missing_fields(name, value, required)

			return problems

		if parameter['type'] == 'array':
			problems = self._item_problems(name, value, parameter['items'])

			return problems

		return []


	def _item_problems(self, name, items, item_parameter):
		""" Returns the problems of the items of an array argument: an item of another type or an object that misses a required field. """

		expected = self.ARGUMENT_TYPES[item_parameter['type']]
		required = item_parameter.get('required', [])

		problems = []
		for position, item in enumerate(items):
			label = '%s[%d]' % (name, position)
			if not isinstance(item, expected):
				problems.append('Argument "%s" must be of type %s.' % (label, item_parameter['type']))
				continue

			problems += self._missing_fields(label, item, required)

		return problems


	def _missing_fields(self, label, value, required):
		""" Returns a problem for every required field missing from an object argument. """

		problems = []
		for field in required:
			if field not in value:
				problems.append('Argument "%s" is missing "%s".' % (label, field))

		return problems


	def _validate_ontology(self, ontology):
		""" Checks that an ontology (entities as nodes and relationships as edges between them) is coherent.

		The checks are:

		- Every entity has its parent (the id without its last `|` level) defined.
		- Every relationship has its parent defined (e.g., `works_on` for `works_on|leads`).
		- The `src` and `dst` of a relationship are those of its parent or descendants of them (e.g., `works_on|leads` can go from
		`person|student` if `works_on` goes from `person`).

		That ids are unique and that the `src` and `dst` of every relationship are entities of the ontology is already checked when it
		is loaded (see [`AgenticGraph.graph_from_files()`][mercury.graph.evidence.AgenticGraph.graph_from_files]).

		Args:
			ontology (AgenticGraph): the ontology. It must be loaded (piloted) before being validated, otherwise that is the only
				problem reported.

		Returns:
			(list): A list of strings, one for each problem found. It is empty if the ontology is valid.
		"""

		if ontology._graph is None:
			return ['Ontology "%s" is not loaded.' % ontology.name]

		ntx		  = ontology._graph.networkx
		relations = self._relation_ends(ntx)

		errors  = self._check_parents(set(ntx.nodes), 'Entity', ontology.name)
		errors += self._check_parents(set(relations), 'Relationship', ontology.name)
		errors += self._check_relation_inheritance(relations)

		return errors


	def _validate_instances(self, ntx):
		""" Returns the problems of a graph of instances that does not match the ontology: an instance that is not under a type of entity
		of the ontology, or an edge without a relationship of the ontology or between instances of other types. """

		types	  = set(self._ontology._graph.networkx.nodes)
		relations = self._relation_ends(self._ontology._graph.networkx)

		return self._check_instances(ntx, types) + self._check_instance_edges(ntx, relations)


	def _check_descriptions(self, ntx):
		""" Returns an error for every instance in ntx without a description or with an empty one. """

		errors = []
		for index, description in sorted(ntx.nodes(data = 'description')):
			if not self._is_text(description):
				errors.append('Instance "%s" has no description: the initial graph needs one for every instance.' % index)

		return errors


	def _is_text(self, value):
		""" Returns True if value is a string that is not empty or only spaces (an empty cell of a .csv file is read as NaN). """

		if not isinstance(value, str):
			return False

		return value.strip() != ''


	def _check_instances(self, ntx, types):
		""" Returns an error for every instance in ntx that is not under a type of entity in types. """

		errors = []
		for index in sorted(ntx.nodes):
			if AgenticGraph.parent_of(index) is None:
				errors.append('Instance "%s" has no type: its id must start with a type of entity of the ontology.' % index)
			elif AgenticGraph.parent_of(index) not in types:
				errors.append('Instance "%s" is of type "%s", which is not in the ontology.' % (index, AgenticGraph.parent_of(index)))

		return errors


	def _check_instance_edges(self, ntx, relations):
		""" Returns the errors of every edge in ntx, sorted by edge id. """

		errors = []
		for src, dst, key, relation in sorted(ntx.edges(keys = True, data = 'relation'), key = lambda edge: str(edge[2])):
			errors += self._check_instance_edge(src, dst, key, relation, relations)

		return errors


	def _check_instance_edge(self, src, dst, key, relation, relations):
		""" Returns the errors of one edge: a missing or unknown relation, or instances of types the relation does not connect. """

		if not isinstance(relation, str):
			return ['Edge "%s" has no relation.' % key]

		if relation not in relations:
			return ['Edge "%s" has relation "%s", which is not in the ontology.' % (key, relation)]

		errors = []
		for end, instance, expected in zip(('src', 'dst'), (src, dst), relations[relation]):
			if AgenticGraph.parent_of(instance) is not None and not AgenticGraph.descends_from(AgenticGraph.parent_of(instance), expected):
				errors.append('Edge "%s": its %s "%s" is not a "%s" as required by "%s".' % (key, end, instance, expected, relation))

		return errors


	def _relation_ends(self, ntx):
		""" Returns a dictionary of relationship id: (src, dst) of the ontology ntx. """

		return {key: (src, dst) for src, dst, key in ntx.edges(keys = True)}


	def _check_relation_inheritance(self, relations):
		""" Returns an error for every src or dst of a relationship that is not that of its parent or a descendant of it. """

		errors = []
		for index, ends in sorted(relations.items()):
			parent = AgenticGraph.parent_of(index)
			if parent in relations:
				errors += self._check_inherited_ends(index, ends, parent, relations[parent])

		return errors


	def _check_inherited_ends(self, index, ends, parent, parent_ends):
		""" Returns an error for each end of a relationship that does not descend from the same end of its parent. """

		errors = []
		for end, concept, expected in zip(('src', 'dst'), ends, parent_ends):
			if not AgenticGraph.descends_from(concept, expected):
				msg = 'Relationship "%s" has %s "%s", which is not a "%s" as required by its parent "%s".'
				errors.append(msg % (index, end, concept, expected, parent))

		return errors


	def _check_parents(self, indices, kind, ontology):
		""" Returns an error for every index whose parent is not in indices. kind and ontology name them in the messages. """

		errors = []
		for index in sorted(indices):
			if AgenticGraph.parent_of(index) is not None and AgenticGraph.parent_of(index) not in indices:
				errors.append('%s "%s" has no parent "%s" in %s.' % (kind, index, AgenticGraph.parent_of(index), ontology))

		return errors
