import os, pickle, uuid

from enum import Enum

from .agentic import Agentic, AgenticRunInvalidRequest, AgenticRunFailed
from .source import Source
from .agentic_graph import AgenticGraph, GraphState, MultiGraph
from .formalizer import Formalizer
from .crawl import Crawl
from .agent import Agent


INDEX_COLLECTION = 'nodes'		# The name of the persisted collection of the index, in its own directory.
INDEX_BATCH_SIZE = 500			# The number of nodes embedded or copied at once.


class NodeStatus(Enum):
	""" The `NodeStatus` is an enumeration of the statuses of a node of an EvidenceGraph. A node stores the value of its status (a
	string) in its `status` attribute.
	"""

	EDITABLE = 'editable'			# Reading text can update the description of the node.
	NON_EDITABLE = 'non_editable'	# The description of the node is never updated (e.g., it was written by hand).


class SearchType(Enum):
	""" The `SearchType` is an enumeration of the nodes that are searched for the candidates of a mention, by their type. It is set
	by the key "search_type" of the configuration of an EvidenceGraph.
	"""

	ROOT = 'root'				# The nodes whose type shares the first level with the type of the mention.
	COMPATIBLE = 'compatible'	# The nodes of the type of the mention, its ancestors or its descendants.
	ALL = 'all'					# Every node.


class EvidenceGraph(Agentic):
	""" The EvidenceGraph is the class that holds the knowledge about one or many sources in the form of a graph.

	## Overview

	This is the core of the architecture.

	It is essentially a multigraph, whose nodes and edges are strictly connected by their ids to the ontology and hold
	information about all the sources that contain every mention to the entities and relationships represented in it
	and evidence metrics associated with each piece of information.

	It delegates, but ultimately controls, its own building process. It pilots itself only up to a point where all its
	tools are ready to be queried and previous persisted state is loaded, but piloting does not include processing
	all the sources available to it. That is done by ordering it to crawl from a starting source id.

	It is the structured memory where the knowledge (defined and limited to by the concepts in the ontology	that created
	the nodes and edges) is stored.

	It is available for:

	- Inspection and correction via deterministic (create, read, update, delete) operations
	- Aggregation of more evidence as a continuous process
	- Integration with upstream and downstream Agentic components

	## Storing the graph

	The EvidenceGraph is a child of `Agentic` directly, not `AgenticGraph`. It does contain a `MultiGraph` to store the data just like
	`AgenticGraph` does. There are enough differences (initialization, capabilities, much larger size) and the commonalities are mostly
	contained in the class `MultiGraph` which both use to justify this decision.

	The graph is persisted to disk using a pickle file and a configuration mechanism identical to that of `AgenticGraph`. The index of
	the search (see below) is saved at the same time, in a directory next to the pickle and named after it (`graphs/e_graph.pickle` →
	`graphs/e_graph_index/`). Without `"persistence"`, neither is saved.

	## Connection to the ontology is via the Formalizer

	An `EvidenceGraph` is connected to exactly one `Formalizer`. The tasks themselves the Formalizer does (`id_nodes` identifying nodes,
	`id_edges` identifying edges and `is_same` determining identity and category membership) are treated as separate functionality to
	make it possible to have them handled by an Agent or an agent that supervises another Agentic, etc.

	The `Formalizer` has one ontology: an `AgenticGraph` whose nodes are the types of entities and whose edges are the types of
	relationships (see [Ontologies in EvidenceGraph](evidence_ontologies.md)). The `EvidenceGraph` reads it through the Formalizer.
	Currently, the ontology is only initialized from its .csv files and nothing modifies it at runtime.

	## Initial graph

	The graph can start from an initial graph: the instances known beforehand and the relationships between them, given as
	`"initial_nodes"` and `"initial_edges"` files in the configuration. They are only loaded when there is no persisted graph. Once the
	Formalizer is connected, the initial graph is checked against its ontology with
	[`Formalizer.validate_initial_graph()`][mercury.graph.evidence.Formalizer.validate_initial_graph] (see
	[Validation](evidence_ontologies.md#validation)). If any problem is found, every problem is
	logged, the EvidenceGraph stops in the `ERR_BUILDING` state and the graph is discarded, so that it is not persisted and is checked
	again on the next start.

	The nodes and edges of the initial graph are given the attributes of the EvidenceGraph (see below) that their files do not have. A
	node can come with its own `status`, e.g., `non_editable` for a description written by hand.

	## Extraction of candidate entities and relationships

	Extraction of candidate entities is controlled via the `"id_nodes"` configuration key that must provide the name of an `Agentic` object
	usable as a tool. In this early implementation, the `"id_nodes"` tool is expected to be the `Formalizer` itself, any replacement should
	provide	a compatible capability.

	The `EvidenceGraph` provides a similar key `"id_edges"`, which must also expect a capability compatible with the corresponding capability
	in the `Formalizer` that still requires research to provide a reliable implementation.

	## Nodes, edges and evidence

	A node is identified by its id, `type|name`, and has these attributes:

	- `description`: the text that tells it apart from other nodes of its type.
	- `aliases`: the texts that have mentioned it.
	- `status`: `editable` (by default) or `non_editable`, the values of `NodeStatus`. The description of a `non_editable` node is never
	  updated.
	- `evidence`: the list of items of evidence.
	- `merges`: how many times a paragraph has been merged into it.

	An edge is identified by its `src`, its `relation` (a type of relationship of the ontology) and its `dst`, and has no description:
	only its `relation` and its `evidence`. Its key in the graph is the `id` of its file, for the initial graph, or an id built from
	`src`, `relation` and `dst`, e.g., `person|Ana -[works_on]-> project|Helios`.

	An item of evidence (see [`build_evidence()`][mercury.graph.evidence.EvidenceGraph.build_evidence]) tells where a node or an edge
	was read and how much it is trusted: the `source_id` of the paragraph, the `source_confidence_score` of the Source and the
	`model_confidence_score` of the model that decided it. Items are appended to a list and never aggregated.

	Nodes and edges are stored by [`create_node()`][mercury.graph.evidence.EvidenceGraph.create_node],
	[`merge_node()`][mercury.graph.evidence.EvidenceGraph.merge_node],
	[`create_edge()`][mercury.graph.evidence.EvidenceGraph.create_edge] and
	[`merge_edge()`][mercury.graph.evidence.EvidenceGraph.merge_edge]. They store what they are given: descriptions and decisions are
	already computed, and the only model they call is the embedding model, to keep the description of a created or changed node in
	the index of the search (before the graph is changed, so that a failure changes nothing). They use three keys of the
	configuration:

	- `"create_threshold"` (0 by default): nodes and edges whose model score is below it are not created.
	- `"evidence_threshold"` (0 by default): nothing is merged into a node or an edge when the model score is below it.
	- `"evidence_top_k"` (no limit by default): only the K items of evidence with the highest model score are kept. It must be an
	  integer of at least 1, or the EvidenceGraph stops in the `ERR_GRAPH_INIT` state.

	A threshold above 1 disables its action, e.g., a `"create_threshold"` of 1.1 only adds evidence to the nodes it already has.

	## Searching for candidates

	[`search_candidates()`][mercury.graph.evidence.EvidenceGraph.search_candidates] returns the known nodes that could be the one a
	mention refers to: the top N nodes whose description is the closest to the paragraph of the mention, with their cosine distance
	(0 is identical, 2 is opposite).

	It searches an index (ChromaDB) with one document per node: the embedding of its description, its type and the first level of its
	type. The index works as the graph does: it is loaded into memory when the EvidenceGraph is piloted, `create_node()` and
	`merge_node()` keep it up to date right away (a node can be found by the next mention of the same paragraph), and it is saved in
	`close()`, together with the graph.

	- A graph built from the initial files is indexed when it is loaded.
	- A graph loaded from its pickle gets its saved index, without embedding anything again. If the index does not have the nodes of
	  the graph with their descriptions, the EvidenceGraph stops in the `ERR_GRAPH_INIT` state: the graph and the index are saved
	  together, so a difference is a symptom of a deeper problem. The message says to delete the directory of the index, so that it is
	  built again.
	- When there is no saved index, or it was built with another embedding model, every node is indexed again and a message is logged.

	Three keys of the configuration set the search. An invalid value stops the EvidenceGraph in the `ERR_GRAPH_INIT` state.

	- `"embedding_model"` (null by default): null is the local model of ChromaDB, downloaded on its first use; a name (e.g.,
	  `"openai/text-embedding-3-small"`) is that model through litellm.
	- `"search_type"` (`"root"` by default): which nodes are searched for a mention, by their type (the values of `SearchType`).
	- `"search_top_n"` (10 by default): N, the number of candidates.

	| `"search_type"` | Nodes searched for a mention of type `person|student` |
	|---|---|
	| `"root"` | Those whose type shares the first level with the type of the mention: every `person`. |
	| `"compatible"` | Those of the type of the mention, its ancestors or its descendants (from the ontology): `person`, `person|student` and its descendants, but not `person|teacher`. |
	| `"all"` | Every node. |

	The type of a mention is read by a model and can be wrong, most often between siblings (a teacher read as a student), and a node
	left out by the filter can never be found. That is why `"root"` is the default.

	## Building the entire EvidenceGraph from Sources

	This is done by "crawling" the sources. The mechanism is similar to "reading" by a human, instead of training over the entire corpus.
	We intentionally, want the system be able to manage the situation where the sources are immense and "reading" everything would
	require an impractical amount of time and resources to be handled gracefully.

	In the case of large corpora, like wikipedia, it is possible to parse them at a high level, just extracting top level titles, index
	those and their corresponding embeddings. The Sources provide that functionality. It is still an open problem to determine how
	"answering a question" can have a budget of resources allocated to read new content in the source and become more knowledgeable
	as a continuous process and not just as a static snapshot of a trained model.

	## Downstream Agentic Integration

	For now, we are researching ways to enforce functionality that is not well supported in the Formalizer (GLiNER2) to be done by Agents.
	Agents, as currently implemented, should be flexible enough to provide functionality compatible with that of the Formalizer, although
	at a much higher computational cost. Expect this to evolve as the integration between Agents and the Formalizer matures.

	## Capabilities (Upstream Agentic Integration)

	The first capability implemented is the ability to crawl a source, extracting all the text content, formalizing it and aggregating it.
	The full implementation of this capability requires proper entity and relationship recognition and aggregation mechanisms.

	The EvidenceGraph, once it can reliably aggregate evidence, should not provide any "guessing" functionality, it must strictly
	behave like a database providing functionality to create, read, update, and delete entities and relationships by a supervisor to
	maintain quality EvidenceGraph as valuable data assets.

	## Querying EvidenceGraph

	The EvidenceGraph is defined as much by what it does as by what **it does not do**: **It does not answer queries in natural language.**
	It is just a multigraph with downstream solution to gather text and formalize it into structured evidence.

	To answer questions about the content of the EvidenceGraph, we use a specialized Agent. The Agent has access to: the EvidenceGraph,
	the Formalizer and the Sources that the EvidenceGraph has. The Agent can use the Formalizer to identify the entities and relationships
	in the query and relate them to the ontology of the EvidenceGraph, possibly including user confirmation.

	Finding the best way to query the EvidenceGraph through the Agent is an ongoing research topic.

	## Known Limitations

	- Reading text does not create or merge nodes and edges yet: `read_text` is a placeholder that does not call the methods above,
	  nor `search_candidates()`.
	- `search_candidates()` is a method, not a capability of the Agentic API yet: it will be one when the EvidenceGraph can be queried.
	- Two different entities with the same type and name have the same id: creating the second one is an error.
	- The size of the EvidenceGraph is limited by the current implementation to a NetworkX multigraph that fits in memory.
	- Some mechanism that allows distributing the computation of one large EvidenceGraph across multiple machines will be necessary.
	- The full implementation of the Source crawling functionality requires the missing mechanisms.
	- Continuous and incomplete (as in the percentage of the source that has been crawled) knowledge acquisition is still an open challenge.

	Args:
		schema (str): a schema (a unique name) to use for the EvidenceGraph's ID.
		extra_args (dict): the configuration for the EvidenceGraph.
		endpoint (Agentic): an optional Endpoint. It becomes part of the EvidenceGraph's ID and is available via `self.endpoint`. If not
			provided, the EvidenceGraph becomes its own Endpoint.
		logger (list): an optional logger to use for logging events. It must provide an `append()` method to add new events.
	"""

	def __init__(self, schema, extra_args, endpoint = None, logger = None):
		super().__init__(my_class = 'evidence_graph', schema = schema, endpoint = endpoint, logger = logger)

		if schema is None:			# This allows finding out the class name (to link tools) without actually instantiating a full object.
			return

		self.states = GraphState

		self.conf = extra_args
		self.name = schema

		self._graph	= None

		self._from_initial_graph = False

		self._create_threshold = None		# Read from the configuration when piloted.
		self._evidence_threshold = None
		self._evidence_top_k = None
		self._embedding_model = None
		self._search_type = None
		self._search_top_n = None

		self._default_embedder = None		# The local model of ChromaDB, created on first use.
		self._working_client = None
		self._working_collection = None				# The in-memory collection of the search, created when piloted.

		self._formalizer = None

		self._ontology = None

		self._id_nodes = None
		self._id_edges = None
		self._is_same  = None

		self._sources = None

		self._meta_ = self._meta()	# Just to make .meta reflect the initial state.


	def _run(self, request):
		""" Runs the EvidenceGraph with the given request.

		(See [`Agentic.run()`][mercury.graph.evidence.Agentic.run].)
		"""

		call = self.call.get(request['name'], None)

		if call is None:
			self.log_error('EvidenceGraph does not have a function named "%s".' % request['name'])
			raise AgenticRunInvalidRequest

		ret = {'finish_reason': 'stop', 'message': call(request['arguments'])}

		return ret


	def _meta(self):
		""" Returns the metadata of the EvidenceGraph.

		(See [`Agentic.meta()`][mercury.graph.evidence.Agentic.meta].)
		"""

		meta = {}
		meta['state'] = GraphState.INITIAL.value

		meta['description'] = self.conf.get('description', '')
		if type(meta['description']) is list:
			meta['description'] = '\n'.join(meta['description'])

		meta['capabilities'] = self._capabilities()

		return meta


	def _dry_run(self, request):
		""" Simulates running the EvidenceGraph with the given request.

			(See [`Agentic.dry_run()`][mercury.graph.evidence.Agentic.dry_run].)

		## NOTE:

		The Endpoint takes care of validating the request according to the capabilities exposed by the EvidenceGraph. It is not necessary to
		validate again here and the Endpoint does not forward the dry_run() request to the EvidenceGraph. This method is provided as a
		requirement of the Agentic interface, but it is only used when you use EvidenceGraphs directly outside of an Endpoint.
		"""

		return {'status': 0, 'description': 'Valid request.'}


	def pilot(self, intent, just_once = False):
		""" Pilots the EvidenceGraph to a new state based on the given intent.

		(See [`Agentic.pilot()`][mercury.graph.evidence.Agentic.pilot].)
		"""

		if self.meta['state'] < 0:
			self.log_error('EvidenceGraph is in error state %d' % self._meta_['state'])

			return

		while self._meta_['state'] < intent:
			if self._meta_['state'] == self.states.INITIAL.value:
				try:
					self._read_settings()

					self._from_initial_graph = False
					from_pickle = False
					self._fname = self.conf.get('persistence', None)
					if self._fname is None:
						self._graph = self._graph_from_initial_files()
					else:
						self._fname = self._fname['path']
						parent_dir	= os.path.dirname(self._fname)

						if parent_dir:
							os.makedirs(parent_dir, exist_ok = True)

						if os.path.isfile(self._fname):
							with open(self._fname, 'rb') as f:
								ntx = pickle.load(f)			# A NetworkX graph object saved by this class.
							self._graph = MultiGraph(data = ntx)
							from_pickle = True
						else:
							self._graph = self._graph_from_initial_files()

					self._create_working_collection()
					self._fill_working_collection(from_pickle)

				except Exception as e:
					self.log_error('Graph could not be created and initialized for EvidenceGraph "%s": %s' % (self.name, e))
					self._meta_['state'] = self.states.ERR_GRAPH_INIT.value
					break

				self._meta_['state'] = self.states.GRAPH_LOADED_OK.value

				if just_once:
					break

			if self._meta_['state'] == self.states.GRAPH_LOADED_OK.value:
				if not self._connect_downstream():
					self._meta_['state'] = self.states.ERR_BUILDING.value

				elif not self._initial_graph_is_valid():
					self._graph = None			# Not to be persisted: the next start would load it from the pickle without validating it.
					self._meta_['state'] = self.states.ERR_BUILDING.value

				else:
					self._meta_['state'] = self.states.READY.value

				break


	def _read_settings(self):
		""" Reads the thresholds, the top K of the evidence and the settings of the search from the configuration. Raises a ValueError
		if any of them, except the thresholds, is not valid.
		"""

		self._create_threshold = self.conf.get('create_threshold', 0)
		self._evidence_threshold = self.conf.get('evidence_threshold', 0)

		evidence_top_k = self.conf.get('evidence_top_k', None)
		is_integer = isinstance(evidence_top_k, int) and not isinstance(evidence_top_k, bool)
		is_valid = evidence_top_k is None or (is_integer and evidence_top_k >= 1)
		if not is_valid:
			raise ValueError('"evidence_top_k" must be an integer of at least 1, or null for no limit, not %r.' % (evidence_top_k,))
		self._evidence_top_k = evidence_top_k

		embedding_model = self.conf.get('embedding_model', None)
		is_name = isinstance(embedding_model, str) and embedding_model != ''
		is_valid = embedding_model is None or is_name
		if not is_valid:
			raise ValueError('"embedding_model" must be a model name, or null for the default model of ChromaDB, not %r.' % (embedding_model,))
		self._embedding_model = embedding_model

		search_type = self.conf.get('search_type', SearchType.ROOT.value)
		valid_search_types = [member.value for member in SearchType]
		if search_type not in valid_search_types:
			valid_text = ', '.join(valid_search_types)
			raise ValueError('"search_type" must be one of %s, not %r.' % (valid_text, search_type))
		self._search_type = SearchType(search_type)

		search_top_n = self.conf.get('search_top_n', 10)
		is_integer = isinstance(search_top_n, int) and not isinstance(search_top_n, bool)
		is_valid = is_integer and search_top_n >= 1
		if not is_valid:
			raise ValueError('"search_top_n" must be an integer of at least 1, not %r.' % (search_top_n,))
		self._search_top_n = search_top_n


	def _graph_from_initial_files(self):
		""" Returns the graph built from the initial graph in the configuration ("initial_nodes" and "initial_edges"), or an empty graph if
		there is none. It is only used when there is no persisted graph.
		"""

		nodes = self.conf.get('initial_nodes', None)
		edges = self.conf.get('initial_edges', None)
		file_format = self.conf.get('file_format', None)

		self._from_initial_graph = nodes is not None

		graph = AgenticGraph.graph_from_files(nodes, edges, file_format)

		self._add_node_attributes(graph.networkx)
		self._add_edge_attributes(graph.networkx)

		return graph


	def _add_node_attributes(self, ntx):
		""" Gives every node of ntx the attributes of a node of an EvidenceGraph that it does not have: its name as its only alias, the
		editable status, no evidence and no merges.
		"""

		for id, data in ntx.nodes(data = True):
			name = id.split('|')[-1]

			self._set_if_missing(data, 'aliases', [name])
			self._set_if_missing(data, 'status', NodeStatus.EDITABLE.value)
			self._set_if_missing(data, 'evidence', [])
			self._set_if_missing(data, 'merges', 0)


	def _add_edge_attributes(self, ntx):
		""" Gives every edge of ntx an empty list of evidence, unless it has one. """

		for _, _, data in ntx.edges(data = True):
			self._set_if_missing(data, 'evidence', [])


	def _set_if_missing(self, data, key, value):
		""" Sets data[key] to value if the key is not in data or its value is missing: None or NaN (an empty cell of a .csv file). """

		current = data.get(key, None)

		is_nan = isinstance(current, float) and current != current
		missing = current is None or is_nan

		if missing:
			data[key] = value


	def _initial_graph_is_valid(self):
		""" Returns True unless the graph has just been built from the initial graph and it does not match the ontology, in which case
		every problem is logged.
		"""

		if not self._from_initial_graph:
			return True

		errors = self._formalizer.validate_initial_graph(self._graph.networkx)

		for error in errors:
			self.log_error('Invalid initial graph in EvidenceGraph %s: %s' % (self.id, error))

		return len(errors) == 0


	def crawl(self, args):
		try:
			source_name = args['source_name']

			children = 'children_by_idx_%s' % source_name
			get_object = 'object_by_idx_%s' % source_name

			source = self.endpoint.agentic_by_capability[children]

			domain = {}
			domain['agentic']	 = source
			domain['children']	 = children
			domain['get_object'] = get_object
			domain['root_id']	 = args['root_id']
			if 'max_depth' in args:
				domain['max_depth'] = args['max_depth']

			target = {'agentic': self, 'target': 'read_text_%s' % self.name, 'serializer': self._serialize_crawl_source}

		except Exception:
			raise AgenticRunFailed

		crawl = Crawl(domain = domain, target = target)

		crawl.run()

		return 'Crawl finished: error: %s, nodes crawled: %d' % (crawl.error, crawl.nodes_done)


	def read_text(self, args):
		# TODO: This is just a dummy to check the Crawl functionality. It only checks types and does nothing.

		try:
			id = args['id']
			has_text = 'text' in args

		except Exception:
			raise AgenticRunFailed

		if not has_text:
			raise AgenticRunFailed

		return 'Test at %s was read.' % id


	def _update_node_description(self, id, mention, text):
		""" Returns the description for an existing node after reading a new mention and paragraph.

		A node with a non-editable description keeps its current description. Other nodes ask the Formalizer to update the description
		using the node's type, current description, new mention and paragraph. This method does not change the graph.
		"""

		node = self._graph.networkx.nodes[id]
		if node['status'] == NodeStatus.NON_EDITABLE.value:
			return node['description']

		type_id = AgenticGraph.parent_of(id)
		arguments = {
			'description': node['description'],
			'mention': mention,
			'type': type_id,
			'text': text
		}
		updated_description = self._formalizer.update_description(arguments)

		return updated_description


	@staticmethod
	def build_evidence(source_id, source_confidence_score, model_confidence_score):
		""" Returns one item of evidence: where a node or an edge was read and how much it is trusted.

		Args:
			source_id (str): the id of the paragraph of a Source where it was read.
			source_confidence_score (float): how much the Source is trusted.
			model_confidence_score (float): how sure the model was when it decided it. The thresholds and the top K of the evidence apply
				to this score.

		Returns:
			(dict): the item of evidence.
		"""

		evidence = {
			'source_id': source_id,
			'source_confidence_score': source_confidence_score,
			'model_confidence_score': model_confidence_score
		}

		return evidence


	def create_node(self, id, description, mention, evidence):
		""" Creates the node id, with its description, the mention as its only alias and its first evidence, unless the model score of
		the evidence is below the "create_threshold" of the configuration, and adds it to the index of the search. The description is
		already computed: the only model it calls is the embedding model, before the graph is changed, so that a failure changes
		nothing.

		Args:
			id (str): the id of the node, `type|name`.
			description (str): the description of the node.
			mention (str): the text that mentions the node.
			evidence (dict): the item of evidence (see `build_evidence()`).

		Returns:
			(bool): True if the node was created, False if the score is below the threshold.

		Raises:
			ValueError: if the node already exists.
		"""

		ntx = self._graph.networkx

		if id in ntx:
			raise ValueError('Node "%s" cannot be created: it already exists.' % id)

		if evidence['model_confidence_score'] < self._create_threshold:
			return False

		embeddings = self._embed([description])			# Before changing the graph: if it fails, nothing has changed.

		ntx.add_node(id, description = description, aliases = [mention], status = NodeStatus.EDITABLE.value, evidence = [evidence],
					 merges = 0)

		self._upsert_nodes([id], [description], embeddings)

		return True


	def merge_node(self, id, description, mention, evidence):
		""" Merges what a paragraph says about the existing node id: appends the evidence, adds the mention to the aliases if it is new,
		sets the description and counts the merge. Nothing is done if the model score of the evidence is below the "evidence_threshold"
		of the configuration. When the description changes, the node is indexed again. The description is already computed: the only
		model it calls is the embedding model, when the description changes and before the graph is changed, so that a failure changes
		nothing.

		With an "evidence_top_k", the evidence itself may not be kept, if it is not among the K items with the highest score, but the
		merge is done anyway: the top K limits what is kept as proof, not what is learnt.

		Args:
			id (str): the id of the node, `type|name`.
			description (str): the new description of the node.
			mention (str): the text that mentions the node.
			evidence (dict): the item of evidence (see `build_evidence()`).

		Returns:
			(bool): True if the node was merged, False if the score is below the threshold.

		Raises:
			ValueError: if the node does not exist.
		"""

		ntx = self._graph.networkx

		if id not in ntx:
			raise ValueError('Node "%s" cannot be merged: it does not exist.' % id)

		if evidence['model_confidence_score'] < self._evidence_threshold:
			return False

		data = ntx.nodes[id]
		description_changes = data['description'] != description

		if description_changes:
			embeddings = self._embed([description])		# Before changing the graph: if it fails, nothing has changed.

		self._append_evidence_within_top_k(data['evidence'], evidence)		# The merge goes on even if this evidence is not kept.

		if mention not in data['aliases']:
			data['aliases'].append(mention)

		data['description'] = description
		data['merges'] += 1

		if description_changes:
			self._upsert_nodes([id], [description], embeddings)

		return True


	def create_edge(self, src, relation, dst, evidence):
		""" Creates the edge (src, relation, dst) with its first evidence, unless one of its ends is not in the graph (e.g., a node that
		was not created because of its score) or the model score of the evidence is below the "create_threshold" of the configuration.

		An edge is identified by (src, relation, dst): its key in the graph is an id built from them (see `_build_edge_id()`), and its
		relation is in its `relation` attribute, like the edges of the initial graph.

		Args:
			src (str): the id of the node the edge goes from.
			relation (str): the id of the type of relationship in the ontology.
			dst (str): the id of the node the edge goes to.
			evidence (dict): the item of evidence (see `build_evidence()`).

		Returns:
			(bool): True if the edge was created, False if one of its ends is not in the graph or the score is below the threshold.

		Raises:
			ValueError: if the edge already exists.
		"""

		ntx = self._graph.networkx

		ends_exist = src in ntx and dst in ntx

		if not ends_exist:
			return False

		if self._find_edge_key(src, relation, dst) is not None:
			raise ValueError('Edge "%s" cannot be created: it already exists.' % self._build_edge_id(src, relation, dst))

		if evidence['model_confidence_score'] < self._create_threshold:
			return False

		key = self._build_edge_id(src, relation, dst)

		ntx.add_edge(src, dst, key = key, relation = relation, evidence = [evidence])

		return True


	def merge_edge(self, src, relation, dst, evidence):
		""" Appends the evidence to the existing edge (src, relation, dst), unless the model score of the evidence is below the
		"evidence_threshold" of the configuration. With an "evidence_top_k", only the K items with the highest score are kept.

		Args:
			src (str): the id of the node the edge goes from.
			relation (str): the id of the type of relationship in the ontology.
			dst (str): the id of the node the edge goes to.
			evidence (dict): the item of evidence (see `build_evidence()`).

		Returns:
			(bool): True if the edge was merged, False if the score is below the threshold.

		Raises:
			ValueError: if the edge does not exist.
		"""

		key = self._find_edge_key(src, relation, dst)

		if key is None:
			raise ValueError('Edge "%s" cannot be merged: it does not exist.' % self._build_edge_id(src, relation, dst))

		if evidence['model_confidence_score'] < self._evidence_threshold:
			return False

		data = self._graph.networkx.edges[src, dst, key]

		self._append_evidence_within_top_k(data['evidence'], evidence)

		return True


	def index_node(self, id):
		""" Adds the node id to the index of the search, or replaces it if it is already there. Its description is embedded, and its
		type and the first level of its type are kept to filter the search.

		Args:
			id (str): the id of the node, `type|name`.

		Raises:
			ValueError: if the node does not exist.
		"""

		ntx = self._graph.networkx

		if id not in ntx:
			raise ValueError('Node "%s" cannot be indexed: it does not exist.' % id)

		self._index_nodes([id])


	def search_candidates(self, paragraph, type):
		""" Returns the top N known nodes that could be the one a mention of the given type refers to: those whose description is the
		closest to the paragraph of the mention, among the nodes that the "search_type" of the configuration allows for its type.

		Args:
			paragraph (str): the paragraph where the mention is.
			type (str): the type of the mention, a type of entity of the ontology.

		Returns:
			(list): the candidates, from the closest to the farthest, as dicts with the `id` of the node and its cosine `distance` to the
				paragraph (0 is identical, 2 is opposite).
		"""

		embeddings = self._embed([paragraph])
		search_filter = self._build_type_filter(type)

		result = self._working_collection.query(query_embeddings = embeddings, n_results = self._search_top_n, where = search_filter,
												include = ['distances'])

		ids = result['ids'][0]			# The result has one list per query embedding: there is only one.
		distances = result['distances'][0]

		candidates = []
		for id, distance in zip(ids, distances):
			candidate = {'id': id, 'distance': distance}
			candidates.append(candidate)

		return candidates


	def _index_nodes(self, ids):
		""" Adds the nodes ids to the working collection, or replaces them, embedding their descriptions in batches. """

		for start in range(0, len(ids), INDEX_BATCH_SIZE):
			batch = ids[start:start + INDEX_BATCH_SIZE]
			self._index_batch(batch)


	def _index_batch(self, ids):
		""" Adds the nodes ids to the working collection, or replaces them, embedding their descriptions at once. """

		ntx = self._graph.networkx

		descriptions = []
		for id in ids:
			description = ntx.nodes[id]['description']
			descriptions.append(description)

		embeddings = self._embed(descriptions)

		self._upsert_nodes(ids, descriptions, embeddings)


	def _upsert_nodes(self, ids, descriptions, embeddings):
		""" Adds the nodes ids to the working collection, or replaces them, with their descriptions and their embeddings, already
		computed. Their type and the first level of their type are kept to filter the search.
		"""

		metadatas = []
		for id in ids:
			node_type = AgenticGraph.parent_of(id)
			root = id.split('|')[0]
			metadata = {'type': node_type, 'root': root}
			metadatas.append(metadata)

		self._working_collection.upsert(ids = ids, embeddings = embeddings, documents = descriptions, metadatas = metadatas)


	def _build_type_filter(self, type):
		""" Returns the filter of the search (a "where" of ChromaDB) for a mention of the given type, as the "search_type" of the
		configuration says, or None to search every node.
		"""

		if self._search_type == SearchType.ROOT:
			root = type.split('|')[0]
			search_filter = {'root': root}
			return search_filter

		if self._search_type == SearchType.COMPATIBLE:
			compatible_types = self._find_compatible_types(type)
			search_filter = {'type': {'$in': compatible_types}}
			return search_filter

		return None


	def _find_compatible_types(self, type):
		""" Returns the types compatible with the given type: itself, its ancestors (from the type) and its descendants (from the
		ontology). A type that is not in the ontology has no descendants.
		"""

		compatible_types = []

		ancestor = type
		while ancestor is not None:
			compatible_types.append(ancestor)
			ancestor = AgenticGraph.parent_of(ancestor)

		concepts = self._ontology._graph.networkx.nodes

		for concept in concepts:
			is_descendant = concept != type and AgenticGraph.descends_from(concept, type)
			if is_descendant:
				compatible_types.append(concept)

		return compatible_types


	def _create_working_collection(self):
		""" Creates the in-memory collection where the nodes are indexed and searched. It has no embedding function (the
		EvidenceGraph computes the embeddings) and uses the cosine distance.
		"""

		import chromadb

		self._working_client = chromadb.EphemeralClient()
		name = 'evidence-graph-%s' % uuid.uuid4().hex			# Ephemeral clients share their collections in a process.
		configuration = {'hnsw': {'space': 'cosine'}}

		self._working_collection = self._working_client.create_collection(name, embedding_function = None, configuration = configuration)


	def _fill_working_collection(self, from_pickle):
		""" Fills the working collection when the graph is loaded. A graph built from the initial files is indexed. A graph loaded
		from its pickle gets its persisted index, which is checked against it, unless there is none or it was built with another
		embedding model: then every node is indexed again and a message is logged.
		"""

		node_list = list(self._graph.networkx.nodes)

		if not from_pickle:
			self._index_nodes(node_list)
			return

		path = self._get_index_path()
		persisted = self._open_persisted_collection(path)

		if persisted is None:
			self.log_message('EvidenceGraph "%s" has no index in "%s": every node is indexed.' % (self.name, path))
			self._index_nodes(node_list)
			return

		persisted_model = persisted.metadata['embedding_model']
		model = self._get_embedding_model_name()

		if persisted_model != model:
			self.log_message('The index of EvidenceGraph "%s" was built with the embedding model "%s", not "%s": every node is indexed.'
							 % (self.name, persisted_model, model))
			self._index_nodes(node_list)
			return

		self._copy_collection(persisted, self._working_collection)
		self._check_working_collection(path)


	def _open_persisted_collection(self, path):
		""" Returns the persisted collection of the index in path, or None if there is none. """

		if not os.path.isdir(path):
			return None

		import chromadb

		client = chromadb.PersistentClient(path = path)
		names = [collection.name for collection in client.list_collections()]

		if INDEX_COLLECTION not in names:
			return None

		collection = client.get_collection(INDEX_COLLECTION)

		return collection


	def _check_working_collection(self, path):
		""" Raises a ValueError if the working collection, just loaded from path, does not have the nodes of the graph with their
		descriptions. The graph and its index are saved together, so a difference is a symptom of a deeper problem.
		"""

		content = self._working_collection.get(include = ['documents'])
		indexed = dict(zip(content['ids'], content['documents']))
		graph_ids = set(self._graph.networkx.nodes)
		indexed_ids = set(indexed)

		missing = sorted(graph_ids - indexed_ids)
		unknown = sorted(indexed_ids - graph_ids)
		different = self._find_nodes_with_another_description(indexed)

		matches = not missing and not unknown and not different

		if not matches:
			raise ValueError('The index in "%s" does not match the graph (nodes missing: %s, unknown: %s, with another description: '
							 '%s). Delete the directory of the index to build it again.' % (path, missing, unknown, different))


	def _find_nodes_with_another_description(self, indexed):
		""" Returns the sorted ids of the nodes of the graph whose description is not the one in indexed (a dict of id: description). """

		ntx = self._graph.networkx

		different = []
		for id, description in indexed.items():
			if id in ntx and ntx.nodes[id]['description'] != description:
				different.append(id)

		return sorted(different)


	def _save_index(self):
		""" Saves the working collection in the directory of the index, replacing what was there, with the name of the embedding
		model in its metadata.
		"""

		import chromadb

		path = self._get_index_path()
		client = chromadb.PersistentClient(path = path)
		names = [collection.name for collection in client.list_collections()]

		if INDEX_COLLECTION in names:
			client.delete_collection(INDEX_COLLECTION)

		configuration = {'hnsw': {'space': 'cosine'}}
		model = self._get_embedding_model_name()
		metadata = {'embedding_model': model}
		persisted = client.create_collection(INDEX_COLLECTION, embedding_function = None, configuration = configuration, metadata = metadata)

		self._copy_collection(self._working_collection, persisted)


	def _copy_collection(self, source, target):
		""" Copies every document of source, with its embedding, into target, in batches. """

		content = source.get(include = ['embeddings', 'documents', 'metadatas'])
		ids = content['ids']

		for start in range(0, len(ids), INDEX_BATCH_SIZE):
			end = start + INDEX_BATCH_SIZE
			batch_ids = ids[start:end]
			batch_embeddings = content['embeddings'][start:end]
			batch_documents = content['documents'][start:end]
			batch_metadatas = content['metadatas'][start:end]
			target.add(ids = batch_ids, embeddings = batch_embeddings, documents = batch_documents, metadatas = batch_metadatas)


	def _delete_working_collection(self):
		""" Deletes the working collection from the in-memory client, which is shared by the process. """

		if self._working_collection is None:
			return

		self._working_client.delete_collection(self._working_collection.name)


	def _get_index_path(self):
		""" Returns the directory of the index, next to the pickle of the graph and named after it (graphs/e_graph.pickle ->
		graphs/e_graph_index).
		"""

		base, _ = os.path.splitext(self._fname)
		path = base + '_index'

		return path


	def _get_embedding_model_name(self):
		""" Returns the name of the embedding model kept with the index: the one in the configuration, or "default". """

		if self._embedding_model is None:
			return 'default'

		return self._embedding_model


	def _find_edge_key(self, src, relation, dst):
		""" Returns the key in the graph of the edge from src to dst with the given relation, or None if there is none. """

		ntx = self._graph.networkx

		if not ntx.has_edge(src, dst):
			return None

		for key, data in ntx[src][dst].items():
			if data.get('relation', None) == relation:
				return key

		return None


	def _build_edge_id(self, src, relation, dst):
		""" Returns the id of the edge (src, relation, dst) built from them, e.g. 'person|Ana -[works_on]-> project|Helios'. It is the key
		of the edges created by `create_edge()`.
		"""

		edge_id = '%s -[%s]-> %s' % (src, relation, dst)

		return edge_id


	def _append_evidence_within_top_k(self, items, evidence):
		""" Appends evidence to the list items and, with an "evidence_top_k", keeps only the K items with the highest model score. The
		new evidence itself is dropped if it is not among them.
		"""

		items.append(evidence)

		if self._evidence_top_k is not None:
			self._remove_least_confident_evidence(items, self._evidence_top_k)


	def _remove_least_confident_evidence(self, items, k):
		""" Removes from the list items, one by one, the item of evidence with the lowest model score until only k are left. The items
		left keep the order in which they were read.
		"""

		while len(items) > k:
			least_confident = min(items, key = self._get_model_score)
			items.remove(least_confident)


	def _get_model_score(self, evidence):
		""" Returns the model score of an item of evidence. """

		return evidence['model_confidence_score']


	def _embed(self, texts):
		""" Returns the embeddings of a list of texts (a list of vectors, in the same order), computed with the embedding model of the
		configuration: the local model of ChromaDB if it is None, or that model through litellm otherwise.
		"""

		if self._embedding_model is None:
			embeddings = self._embed_with_default_model(texts)
			return embeddings

		import litellm

		response = litellm.embedding(model = self._embedding_model, input = texts)
		embeddings = [item['embedding'] for item in response.data]

		return embeddings


	def _embed_with_default_model(self, texts):
		""" Returns the embeddings of a list of texts computed with the local model of ChromaDB. """

		default_embedder = self._get_or_create_default_embedder()
		embeddings = default_embedder(texts)

		return embeddings


	def _get_or_create_default_embedder(self):
		""" Returns the local model of ChromaDB, creating it the first time it is needed (it is downloaded on its first use). """

		if self._default_embedder is None:
			from chromadb.utils.embedding_functions.onnx_mini_lm_l6_v2 import ONNXMiniLM_L6_V2

			self._default_embedder = ONNXMiniLM_L6_V2()

		return self._default_embedder


	def _connect_downstream(self):
		""" Connects the EvidenceGraph to downstream components or systems.

		This parses the configuration and locates every necessary downstream Agentic: the Formalizer, its ontology, Agentics with
		capabilities to do entity extraction, etc. and the Sources.

		Returns:
			(bool): True if the connection was successful, False otherwise.
		"""

		agentics = self.conf.get('agentics', None)

		if agentics is None:
			self.log_error('No agentics configuration found in EvidenceGraph "%s".' % self.name)

			return False

		try:
			formalizer	= agentics['formalizer']

			assert type(formalizer) is str and formalizer != ''

			id_nodes = agentics['id_nodes']
			id_edges = agentics['id_edges']
			is_same	 = agentics['is_same']
			sources	 = agentics['sources']

			if type(sources) is not list:
				assert type(sources) is str
				sources = [sources]

		except:
			self.log_error('Error parsing agentics configuration in EvidenceGraph "%s".' % self.name)

			return False

		endpoint_name = self.id.split('/')[0]

		ag = Formalizer(schema = None, extra_args = None)
		class_name_formalizer = ag.id

		key = '%s/%s_%s' % (endpoint_name, class_name_formalizer, formalizer)

		if key not in self.tools:
			self.log_error('Formalizer "%s" not found in tools for EvidenceGraph "%s".' % (formalizer, self.name))

			return False

		self._formalizer = self.tools[key]

		self._ontology = self._formalizer._ontology

		ag = Agent(schema = None, extra_args = None)
		class_name_agent = ag.id

		def get_tool(name):
			key = '%s/%s_%s' % (endpoint_name, class_name_formalizer, name)

			if key in self.tools:
				return self.tools[key]

			key = '%s/%s_%s' % (endpoint_name, class_name_agent, name)
			if key in self.tools:
				return self.tools[key]

			return None

		if id_nodes is not None:
			self._id_nodes = get_tool(id_nodes)

			if self._id_nodes is None:
				self.log_error('"id_nodes" tool "%s" not found for EvidenceGraph "%s".' % (id_nodes, self.name))
				return False

		if id_edges is not None:
			self._id_edges = get_tool(id_edges)

			if self._id_edges is None:
				self.log_error('"id_edges" tool "%s" not found for EvidenceGraph "%s".' % (id_edges, self.name))
				return False

		if is_same is not None:
			self._is_same = get_tool(is_same)

			if self._is_same is None:
				self.log_error('"is_same" tool "%s" not found for EvidenceGraph "%s".' % (is_same, self.name))
				return False

		ag = Source(schema = None, extra_args = None)
		class_name_source = ag.id

		self._sources = []
		for source in sources:
			key = '%s/%s_%s' % (endpoint_name, class_name_source, source)

			if key in self.tools:
				self._sources.append(self.tools[key])
			else:
				self.log_error('"sources" tool "%s" not found for EvidenceGraph "%s".' % (source, self.name))
				return False

		return True


	def close(self, endpoint_locked):
		""" Closes the EvidenceGraph, persists it to disk and releases any resources it holds.

		(See [`Agentic.close()`][mercury.graph.evidence.Agentic.close].)
		"""

		if endpoint_locked and self._graph is not None and self._fname is not None:
			ntx = self._graph.networkx
			with open(self._fname, 'wb') as f:
				pickle.dump(ntx, f)

			if self._working_collection is not None:
				self._save_index()

		self._graph	= None

		self._delete_working_collection()

		self._default_embedder = None
		self._working_client = None
		self._working_collection = None

		self._formalizer = None
		self._ontology = None

		self._id_nodes = None
		self._id_edges = None
		self._is_same  = None

		self._sources = None


	def _capabilities(self):
		""" Returns the capabilities of the EvidenceGraph.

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

		name_crawl	= 'crawl_source_%s' % self.name
		name_target	= 'read_text_%s' % self.name

		self.call = {name_crawl: self.crawl, name_target: self.read_text}

		return [
			{
				'type': 'function',
				'function': {
					'name': name_crawl,
					'description': (
						'Crawl a source tree from a given ID and send each text to the target "%s" function.' % name_target
					),
					'parameters': {
						'type': 'object',
						'properties': {
							'source_name': {
								'type': 'string',
								'description': 'Name of the source to crawl.'
							},
							'root_id': {
								'type': 'string',
								'description': 'ID containing the source name and source index from which the crawl starts.'
							},
							'max_depth': {
								'type': 'integer',
								'minimum': 0,
								'description': 'Maximum number of child levels to crawl below root_id. Zero processes only root_id.'
							}
						},
						'required': ['source_name', 'root_id']
					},
					'returns': {
						'type': 'dict',
						'items': {
							'key': 'description'
						}
					}
				}
			},
			{
				'type': 'function',
				'function': {
					'name': name_target,
					'description': 'Read and process text from a given source.',
					'parameters': {
						'type': 'object',
						'properties': {
							'id': {
								'type': 'string',
								'description': 'ID containing the source name and source index.'
							},
							'text': {
								'type': 'string',
								'description': 'Text content to read.'
							}
						},
						'required': ['id', 'text']
					},
					'returns': {
						'type': 'dict',
						'items': {
							'key': 'description'
						}
					}
				}
			}
		]


	@staticmethod
	def _serialize_crawl_source(id, obj):
		"""
		This is a crawl serializer to convert objects returned by a Source's object_by_idx_ capability into an object as expected by
		this class's read_text_ capability.

		Args:
			id (str): The ID containing the source name and source index.
			obj (dict): The object returned by the Source's object_by_idx_ capability.

		Returns:
			(dict): The serialized object as expected by the read_text_ capability. Or None if the object has no text.
		"""

		typ = obj.get('type')

		if typ is None:
			return None

		if typ == 'object':
			return None

		if typ.startswith('SourceEntity:'):
			return {'id': id, 'text': obj['description']}

		return {'id': id, 'text': obj['content']}

