import copy
import pickle
import shutil
import zlib
from unittest.mock import Mock

import chromadb
import pandas as pd
import pytest
from mercury.graph.evidence.agentic import AgenticRunFailed

from mercury.graph.evidence import AgenticGraph, EvidenceGraph
from mercury.graph.evidence.agentic import AgenticRunInvalidRequest
from mercury.graph.evidence.evidence_graph import NodeStatus, SearchType


class Downstream:
	"""Provides the Formalizer attributes used by EvidenceGraph connections."""

	def __init__(self, ontology = None):
		"""Creates an ontology placeholder for connection assertions, or keeps the given ontology."""
		self._ontology = object() if ontology is None else ontology


def _agentics(sources = 'source'):
	"""Returns a minimal complete downstream configuration."""
	return {'formalizer': 'main', 'id_nodes': 'nodes', 'id_edges': 'edges', 'is_same': 'same', 'sources': sources}


_REAL_EMBED = EvidenceGraph._embed		# Kept before the fixture fake_embed replaces it, to test it.


def _fake_embed(texts):
	"""Returns embeddings without a model: every word adds 1 to one of 64 positions, so texts that share words are close. It uses
	crc32 because hash() changes between runs of Python."""
	embeddings = []
	for text in texts:
		vector = [0.0] * 64
		for word in text.lower().split():
			position = zlib.crc32(word.strip('.,').encode()) % 64
			vector[position] += 1.0
		embeddings.append(vector)
	return embeddings


class _FakeEmbed:
	"""Stands in for EvidenceGraph._embed (see _fake_embed) and records the texts it embeds."""

	def __init__(self):
		self.texts = []

	def __call__(self, texts):
		self.texts.extend(texts)
		embeddings = _fake_embed(texts)
		return embeddings


@pytest.fixture(autouse = True)
def fake_embed(monkeypatch):
	"""Replaces the embedding model of the EvidenceGraph in every test (no model download, no network) and returns the fake, to
	check what it embeds."""
	fake = _FakeEmbed()
	monkeypatch.setattr(EvidenceGraph, '_embed', fake)
	return fake


def _connected_graph(schema = 'graph', persistence = None, sources = 'source', ontology = None, logger = None, **extra_args):
	"""Returns an EvidenceGraph with all configured downstream tools attached."""
	conf = dict(extra_args, agentics = _agentics(sources))
	if persistence is not None:
		conf['persistence'] = {'path': str(persistence)}
	graph = EvidenceGraph(schema = schema, extra_args = conf, logger = logger)
	formalizer = Downstream(ontology)
	tools = {
		'%s/formalizer_main' % graph.id: formalizer,
		'%s/formalizer_nodes' % graph.id: object(),
		'%s/agent_edges' % graph.id: object(),
		'%s/formalizer_same' % graph.id: object()
	}
	for source in sources if type(sources) is list else [sources]:
		tools['%s/source_%s' % (graph.id, source)] = object()
	graph.tools.update(tools)
	return graph, formalizer, tools


def test_evidence_graph_metadata_and_requests():
	"""Verifies construction, metadata, request dispatch, and request errors."""
	logger = []
	graph = EvidenceGraph(schema = 'any', extra_args = {'description': ['First line.', 'Second line.']}, logger = logger)

	assert type(graph) is EvidenceGraph
	assert graph.meta['state'] == graph.states.INITIAL.value
	assert graph.meta['description'] == 'First line.\nSecond line.'
	assert graph.meta['capabilities'][0]['function']['name'] == 'crawl_source_any'
	assert graph.dry_run({}) == {'status': 0, 'description': 'Valid request.'}

	graph.call['test'] = lambda args: args['index']
	assert graph._run({'name': 'test', 'arguments': {'index': 'index'}})['message'] == 'index'

	with pytest.raises(AgenticRunInvalidRequest):
		graph._run({'name': 'missing', 'arguments': {'index': 'index'}})
	with pytest.raises(KeyError, match = 'index'):
		graph._run({'name': 'test', 'arguments': {}})

	assert len(logger) == 1


def test_evidence_graph_allows_schema_discovery_without_configuration():
	"""Verifies construction for callers that only need the class identity."""
	graph = EvidenceGraph(schema = None, extra_args = None)

	assert graph.id == 'evidence_graph'
	assert graph.states.__name__ == 'AlwaysReadyState'


def test_evidence_graph_pilots_empty_and_connected_graphs():
	"""Verifies one-step initialization and successful downstream connection."""
	empty = EvidenceGraph(schema = 'empty', extra_args = {})
	empty.pilot(empty.states.READY.value, just_once = True)
	assert empty.meta['state'] == empty.states.GRAPH_LOADED_OK.value
	empty.pilot(empty.states.READY.value)
	assert empty.meta['state'] == empty.states.ERR_BUILDING.value

	graph, formalizer, tools = _connected_graph()
	graph.pilot(graph.states.READY.value)

	assert graph.meta['state'] == graph.states.READY.value
	assert graph._formalizer is formalizer
	assert graph._ontology is formalizer._ontology
	assert graph._id_nodes is tools['%s/formalizer_nodes' % graph.id]
	assert graph._id_edges is tools['%s/agent_edges' % graph.id]
	assert graph._is_same is tools['%s/formalizer_same' % graph.id]
	assert graph._sources == [tools['%s/source_source' % graph.id]]


def test_evidence_graph_handles_connection_errors():
	"""Verifies missing and incomplete downstream configurations are rejected."""
	missing = EvidenceGraph(schema = 'missing', extra_args = {}, logger = [])
	assert missing._connect_downstream() is False

	invalid = EvidenceGraph(schema = 'invalid', extra_args = {'agentics': {}}, logger = [])
	assert invalid._connect_downstream() is False

	graph, _, tools = _connected_graph(schema = 'errors')
	for key in ['%s/formalizer_main' % graph.id, '%s/formalizer_nodes' % graph.id, '%s/agent_edges' % graph.id,
		'%s/formalizer_same' % graph.id, '%s/source_source' % graph.id]:
		missing_graph, _, _ = _connected_graph(schema = 'errors')
		del missing_graph.tools[key]
		assert missing_graph._connect_downstream() is False

	assert graph._connect_downstream() is True
	assert len(tools) == 5


def test_evidence_graph_persists_and_reloads_graph(tmp_path):
	"""Verifies persistence creates parent directories and reloads graph data."""
	path = tmp_path / 'graphs' / 'evidence.pkl'
	graph, formalizer, _ = _connected_graph(schema = 'persisted', persistence = path, sources = ['first', 'second'])
	graph.pilot(graph.states.READY.value)
	graph.close(True)

	assert path.is_file()
	with open(path, 'rb') as f:
		assert pickle.load(f).number_of_nodes() == 0
	assert graph._graph is graph._formalizer is graph._ontology is None

	reloaded, reloaded_formalizer, _ = _connected_graph(schema = 'persisted', persistence = path, sources = ['first', 'second'])
	reloaded.pilot(reloaded.states.READY.value)
	assert reloaded.meta['state'] == reloaded.states.READY.value
	assert reloaded._formalizer is reloaded_formalizer
	reloaded.close(False)


def test_evidence_graph_handles_initialization_errors_and_crawling():
	"""Verifies initialization failures and rejection of invalid crawl arguments."""
	logger = []
	broken = EvidenceGraph(schema = 'broken', extra_args = {'persistence': {'path': None}}, logger = logger)
	broken.pilot(broken.states.READY.value)
	assert broken.meta['state'] == broken.states.ERR_GRAPH_INIT.value
	broken.pilot(broken.states.READY.value)
	assert len(logger) == 2
	with pytest.raises(AgenticRunFailed):
		broken.crawl('source')

	graph, _, _ = _connected_graph(schema = 'crawl')
	with pytest.raises(AgenticRunFailed):
		graph.crawl('source')
	graph.pilot(graph.states.READY.value)
	with pytest.raises(AgenticRunFailed):
		graph.crawl('source')


@pytest.mark.parametrize('max_depth, expected_ids', [
	(None, ['source', 'source|heading', 'source|text']),
	(0, ['source']),
	(1, ['source', 'source|heading']),
	(2, ['source', 'source|heading', 'source|text']),
])
def test_evidence_graph_crawls_source_through_endpoint(max_depth, expected_ids):
	"""Resolve source capabilities through the endpoint and deliver serialized text within the optional depth limit."""
	objects = {
		'source': {'type': 'object'},
		'source|heading': {'type': 'SourceEntity: HEADER_1', 'description': 'Heading'},
		'source|text': {'type': 'SourceLeaf: TEXT', 'content': 'Body text'},
	}
	children = {'source': ['source|heading'], 'source|heading': ['source|text']}

	def run_source(request):
		"""Return source objects or child ids for a capability request dictionary."""
		index = request['arguments']['index']
		if request['name'] == 'children_by_idx_source':
			message = children.get(index)
		else:
			assert request['name'] == 'object_by_idx_source'
			message = objects[index]
		return {'finish_reason': 'stop', 'message': message}

	source = Mock()
	source._run.side_effect = run_source
	endpoint = Mock(id = 'endpoint', agentic_by_capability = {'children_by_idx_source': source})
	graph = EvidenceGraph(schema = 'crawl', extra_args = {}, endpoint = endpoint)
	read_text = Mock(wraps = graph.read_text)
	graph.call['read_text_crawl'] = read_text
	args = {'source_name': 'source', 'root_id': 'source'}
	if max_depth is not None:
		args['max_depth'] = max_depth

	graph.run({'name': 'crawl_source_crawl', 'arguments': args})

	visited = [call.args[0]['arguments']['index'] for call in source._run.call_args_list
			   if call.args[0]['name'] == 'object_by_idx_source']
	assert visited == expected_ids
	expected_text = {'source|heading': 'Heading', 'source|text': 'Body text'}
	assert [call.args[0] for call in read_text.call_args_list] == [
		{'id': index, 'text': expected_text[index]} for index in expected_ids if index in expected_text
	]


@pytest.mark.parametrize('args', [
	{},
	{'source_name': 'missing', 'root_id': 'source'},
	{'source_name': 'source'},
])
def test_evidence_graph_rejects_incomplete_crawl_configuration(args):
	"""Reject missing crawl arguments or an unavailable source before invoking any source capability."""
	source = Mock()
	endpoint = Mock(id = 'endpoint', agentic_by_capability = {'children_by_idx_source': source})
	graph = EvidenceGraph(schema = 'crawl', extra_args = {}, endpoint = endpoint)

	with pytest.raises(AgenticRunFailed):
		graph.run({'name': 'crawl_source_crawl', 'arguments': args})

	source._run.assert_not_called()


@pytest.mark.parametrize('args', [None, {}, {'id': 'source|text'}, {'text': 'Body text'}])
def test_evidence_graph_read_text_requires_id_and_text(args):
	"""Reject incomplete text-reading requests without relying on the placeholder's success message."""
	graph = EvidenceGraph(schema = 'crawl', extra_args = {})

	with pytest.raises(AgenticRunFailed):
		graph.run({'name': 'read_text_crawl', 'arguments': args})


@pytest.mark.parametrize('obj, expected', [
	({}, None),
	({'type': 'object', 'content': 'Container'}, None),
	({'type': 'SourceEntity: HEADER_1', 'description': 'Heading', 'content': 'Other'}, {'id': 'source|text', 'text': 'Heading'}),
	({'type': 'SourceLeaf: TEXT', 'description': 'Other', 'content': 'Body text'}, {'id': 'source|text', 'text': 'Body text'}),
])
def test_evidence_graph_serializes_source_objects(obj, expected):
	"""Skip objects without text and select entity descriptions or leaf content while preserving the source id."""
	assert EvidenceGraph._serialize_crawl_source('source|text', obj) == expected


def _csv(directory, name, rows):
	"""Writes rows (a list of dicts) as a tab separated .csv file in directory and returns it as a file of a configuration."""
	path = directory / ('%s.csv' % name)
	pd.DataFrame(rows).to_csv(path, index = False, sep = '\t')
	return {'type': 'csv', 'path': str(path)}


def _school_ontology(directory):
	"""Returns a ready ontology of persons, students, projects and schools, with relationships between them."""
	entities = ['person', 'person|student', 'person|student|graduate', 'person|teacher', 'project', 'organization', 'organization|school']
	relations = [('works_on', 'person', 'project'), ('works_on|leads', 'person', 'project'), ('teaches_at', 'person|teacher', 'organization|school')]
	ontology = AgenticGraph(schema = 'ontology', extra_args = {
		'nodes': _csv(directory, 'entities', [{'id': i, 'definition': 'A %s.' % i} for i in entities]),
		'edges': _csv(directory, 'relationships', [{'id': i, 'src': s, 'dst': d, 'definition': 'To %s.' % i} for i, s, d in relations])
	})
	ontology.pilot(ontology.states.READY.value)
	return ontology


def _seeded_graph(directory, nodes, edges, logger = None, persistence = None):
	"""Returns an EvidenceGraph whose initial graph has the given node ids, each one with a description, and (src, dst, relation, id)
	edges."""
	initial_nodes = _csv(directory, 'initial_nodes', [{'id': i, 'description': 'Description of %s.' % i} for i in nodes])
	initial_edges = _csv(directory, 'initial_edges', [{'src': s, 'dst': d, 'relation': r, 'id': i} for s, d, r, i in edges])
	graph, _, _ = _connected_graph(schema = 'seeded', persistence = persistence, ontology = _school_ontology(directory), logger = logger,
								   initial_nodes = initial_nodes, initial_edges = initial_edges)
	return graph


VALID_NODES = ['person|student|Noah', 'person|teacher|Elena', 'project|Helios', 'organization|school|Riverside']
VALID_EDGES = [('person|student|Noah', 'project|Helios', 'works_on|leads', 'noah_helios'),
			   ('person|teacher|Elena', 'organization|school|Riverside', 'teaches_at', 'elena_riverside')]


def test_evidence_graph_ignores_its_initial_graph_when_there_is_a_pickle(tmp_path):
	"""The initial graph is only loaded when the pickle does not exist."""
	path = tmp_path / 'graphs' / 'evidence.pkl'
	empty, _, _ = _connected_graph(schema = 'seeded', persistence = path)
	empty.pilot(empty.states.READY.value)
	empty.close(True)

	graph = _seeded_graph(tmp_path, VALID_NODES, VALID_EDGES, persistence = path)
	graph.pilot(graph.states.READY.value)

	assert graph.meta['state'] == graph.states.READY.value
	assert graph._graph.networkx.number_of_nodes() == 0


def _loaded_graph(directory, nodes, edges = None, persistence = None, logger = None, **settings):
	"""Returns an EvidenceGraph with the given settings, piloted until its graph is loaded, whose initial graph has the given node
	rows (dicts) and (src, dst, relation, id) edges, if any."""
	initial = {'initial_nodes': _csv(directory, 'initial_nodes', nodes)}
	if edges is not None:
		initial['initial_edges'] = _csv(directory, 'initial_edges', [{'src': s, 'dst': d, 'relation': r, 'id': i} for s, d, r, i in edges])
	graph, _, _ = _connected_graph(schema = 'loaded', persistence = persistence, logger = logger, **initial, **settings)
	graph.pilot(graph.states.READY.value, just_once = True)
	return graph


def test_evidence_graph_gives_its_initial_graph_the_attributes_of_nodes_and_edges(tmp_path):
	"""Every node of the initial graph gets its name as alias, the editable status, no evidence and no merges; every edge, no
	evidence."""
	nodes = [{'id': 'person|student|Noah', 'description': 'A student.'}, {'id': 'project|Helios', 'description': 'A project.'}]
	graph = _loaded_graph(tmp_path, nodes, [('person|student|Noah', 'project|Helios', 'works_on', 'noah_helios')])
	ntx = graph._graph.networkx

	assert graph.meta['state'] == graph.states.GRAPH_LOADED_OK.value
	assert ntx.nodes['person|student|Noah'] == {'description': 'A student.', 'aliases': ['Noah'], 'status': NodeStatus.EDITABLE.value,
												'evidence': [], 'merges': 0}
	assert ntx.nodes['project|Helios']['aliases'] == ['Helios']
	assert ntx.nodes['person|student|Noah']['evidence'] is not ntx.nodes['project|Helios']['evidence']
	assert ntx.edges['person|student|Noah', 'project|Helios', 'noah_helios']['evidence'] == []


def test_evidence_graph_keeps_the_status_of_its_initial_graph(tmp_path):
	"""A status given in the initial graph is kept, and an empty cell gets the editable status."""
	nodes = [{'id': 'person|teacher|Elena', 'description': 'A teacher.', 'status': NodeStatus.NON_EDITABLE.value},
			 {'id': 'project|Helios', 'description': 'A project.', 'status': None}]
	graph = _loaded_graph(tmp_path, nodes)
	ntx = graph._graph.networkx

	assert ntx.nodes['person|teacher|Elena']['status'] == NodeStatus.NON_EDITABLE.value
	assert ntx.nodes['project|Helios']['status'] == NodeStatus.EDITABLE.value


def test_evidence_graph_keeps_the_attributes_of_a_reloaded_graph(tmp_path):
	"""The aliases, evidence and merges of a node are persisted in the pickle and reloaded as they were."""
	path = tmp_path / 'graphs' / 'evidence.pkl'
	graph = _loaded_graph(tmp_path, [{'id': 'project|Helios', 'description': 'A project.'}], persistence = path)
	node = graph._graph.networkx.nodes['project|Helios']
	node['aliases'].append('the project')
	node['evidence'].append({'source_id': 'source|1', 'source_confidence_score': 1.0, 'model_confidence_score': 0.9})
	node['merges'] = 1
	expected = dict(node)
	graph.close(True)

	reloaded = _loaded_graph(tmp_path, [], persistence = path)

	assert reloaded._graph.networkx.nodes['project|Helios'] == expected


def _empty_graph(logger = None, **settings):
	"""Returns an EvidenceGraph with the given settings, piloted until its graph (empty) is loaded."""
	graph = EvidenceGraph(schema = 'nodes', extra_args = settings, logger = logger)
	graph.pilot(graph.states.READY.value, just_once = True)
	return graph


def _evidence(score, source_id = 'source|1'):
	"""Returns an item of evidence with the given model score and a source score of 1."""
	return EvidenceGraph.build_evidence(source_id, 1.0, score)


def test_evidence_graph_builds_an_item_of_evidence():
	"""An item of evidence has the id of its source, the score of the source and the score of the model."""
	evidence = EvidenceGraph.build_evidence('source|1', 0.8, 0.6)

	assert evidence == {'source_id': 'source|1', 'source_confidence_score': 0.8, 'model_confidence_score': 0.6}


def test_evidence_graph_reads_its_default_settings():
	"""Without settings, every node and every evidence is stored, there is no limit of evidence, and the search uses the default
	model of ChromaDB, the root of the type of the mention and a top 10."""
	graph = _empty_graph()

	assert graph.meta['state'] == graph.states.GRAPH_LOADED_OK.value
	assert graph._create_threshold == 0
	assert graph._evidence_threshold == 0
	assert graph._evidence_top_k is None
	assert graph._embedding_model is None
	assert graph._search_type == SearchType.ROOT
	assert graph._search_top_n == 10


def test_evidence_graph_reads_its_search_settings():
	"""The embedding model, the type of search and the top N are read from the configuration."""
	graph = _empty_graph(embedding_model = 'openai/text-embedding-3-small', search_type = 'compatible', search_top_n = 5)

	assert graph.meta['state'] == graph.states.GRAPH_LOADED_OK.value
	assert graph._embedding_model == 'openai/text-embedding-3-small'
	assert graph._search_type == SearchType.COMPATIBLE
	assert graph._search_top_n == 5


@pytest.mark.parametrize('value', [0, -1, 2.5, '10', True])
def test_evidence_graph_stops_on_an_invalid_top_k(value):
	"""An invalid top K of the evidence is logged and stops the EvidenceGraph in an error state, instead of falling back to no limit."""
	logger = []
	graph = _empty_graph(logger = logger, evidence_top_k = value)

	assert graph.meta['state'] == graph.states.ERR_GRAPH_INIT.value
	assert 'evidence_top_k' in logger[-1]['error']


@pytest.mark.parametrize('value', ['', 1, ['x']])
def test_evidence_graph_stops_on_an_invalid_embedding_model(value):
	"""An embedding model that is not a name is logged and stops the EvidenceGraph in an error state."""
	logger = []
	graph = _empty_graph(logger = logger, embedding_model = value)

	assert graph.meta['state'] == graph.states.ERR_GRAPH_INIT.value
	assert 'embedding_model' in logger[-1]['error']


@pytest.mark.parametrize('value', ['rot', 'ROOT', None, 1])
def test_evidence_graph_stops_on_an_invalid_search_type(value):
	"""A type of search that is not one of its values is logged and stops the EvidenceGraph in an error state."""
	logger = []
	graph = _empty_graph(logger = logger, search_type = value)

	assert graph.meta['state'] == graph.states.ERR_GRAPH_INIT.value
	assert 'search_type' in logger[-1]['error']


@pytest.mark.parametrize('value', [0, -1, 2.5, '10', True, None])
def test_evidence_graph_stops_on_an_invalid_top_n(value):
	"""An invalid top N of the search is logged and stops the EvidenceGraph in an error state."""
	logger = []
	graph = _empty_graph(logger = logger, search_top_n = value)

	assert graph.meta['state'] == graph.states.ERR_GRAPH_INIT.value
	assert 'search_top_n' in logger[-1]['error']


class _RecordingLitellmEmbedding:
	"""Stands in for litellm.embedding: records its calls and returns one vector per text."""

	def __init__(self):
		self.calls = []

	def __call__(self, model, input):
		self.calls.append((model, input))
		data = [{'embedding': [float(i), 1.0]} for i in range(len(input))]
		return Mock(data = data)


class _FakeDefaultModel:
	"""Stands in for the local model of ChromaDB: counts how many times it is created and embeds a text as its length."""

	created = 0

	def __init__(self):
		_FakeDefaultModel.created += 1

	def __call__(self, texts):
		embeddings = [[float(len(text))] for text in texts]
		return embeddings


def test_evidence_graph_embeds_with_litellm_when_a_model_is_named(monkeypatch):
	"""With an embedding model in the configuration, the texts are embedded by that model through litellm."""
	fake_embedding = _RecordingLitellmEmbedding()
	monkeypatch.setattr('litellm.embedding', fake_embedding)
	graph = _empty_graph(embedding_model = 'openai/text-embedding-3-small')

	embeddings = _REAL_EMBED(graph, ['Ana leads Helios.', 'Helios is a solar car.'])

	assert fake_embedding.calls == [('openai/text-embedding-3-small', ['Ana leads Helios.', 'Helios is a solar car.'])]
	assert embeddings == [[0.0, 1.0], [1.0, 1.0]]


def test_evidence_graph_embeds_with_the_default_model_created_once(monkeypatch):
	"""Without an embedding model, the texts are embedded by the local model of ChromaDB, which is created only once."""
	monkeypatch.setattr(_FakeDefaultModel, 'created', 0)
	monkeypatch.setattr('chromadb.utils.embedding_functions.onnx_mini_lm_l6_v2.ONNXMiniLM_L6_V2', _FakeDefaultModel)
	graph = _empty_graph()

	first = _REAL_EMBED(graph, ['Ana'])
	second = _REAL_EMBED(graph, ['Helios'])

	assert first == [[3.0]]
	assert second == [[6.0]]
	assert _FakeDefaultModel.created == 1


def test_evidence_graph_creates_an_empty_working_collection():
	"""When piloted, the EvidenceGraph has an empty collection for the search, with the cosine distance."""
	graph = _empty_graph()

	assert graph._working_collection.count() == 0
	assert graph._working_collection.configuration_json['hnsw']['space'] == 'cosine'


def test_evidence_graphs_do_not_share_their_working_collections():
	"""Two EvidenceGraphs in the same process have different collections: what one indexes is not in the other."""
	graph = _empty_graph()
	other = _empty_graph()
	graph.create_node('person|student|Ana', 'Ana leads Helios.', 'Ana', _evidence(1.0))

	graph.index_node('person|student|Ana')

	assert graph._working_collection.count() == 1
	assert other._working_collection.count() == 0


def test_evidence_graph_indexes_a_node():
	"""A node is indexed with its id, its description, its embedding, its type and the first level of its type."""
	graph = _empty_graph()
	graph.create_node('person|student|Ana', 'Ana leads Helios.', 'Ana', _evidence(1.0))

	graph.index_node('person|student|Ana')

	document = graph._working_collection.get(ids = ['person|student|Ana'], include = ['documents', 'metadatas', 'embeddings'])
	expected_embedding = _fake_embed(['Ana leads Helios.'])[0]
	assert document['documents'] == ['Ana leads Helios.']
	assert document['metadatas'] == [{'type': 'person|student', 'root': 'person'}]
	assert list(document['embeddings'][0]) == pytest.approx(expected_embedding)


def test_evidence_graph_indexes_a_node_again_when_its_description_changes():
	"""Indexing a node again replaces its document: there is still one, with the new description and its embedding."""
	graph = _empty_graph()
	graph.create_node('person|student|Ana', 'Ana leads Helios.', 'Ana', _evidence(1.0))
	graph.index_node('person|student|Ana')
	graph.merge_node('person|student|Ana', 'Ana builds solar cars.', 'Ana', _evidence(1.0))

	graph.index_node('person|student|Ana')

	document = graph._working_collection.get(ids = ['person|student|Ana'], include = ['documents', 'embeddings'])
	expected_embedding = _fake_embed(['Ana builds solar cars.'])[0]
	assert graph._working_collection.count() == 1
	assert document['documents'] == ['Ana builds solar cars.']
	assert list(document['embeddings'][0]) == pytest.approx(expected_embedding)


def test_evidence_graph_does_not_index_a_missing_node():
	"""Indexing a node that is not in the graph is an error."""
	graph = _empty_graph()

	with pytest.raises(ValueError):
		graph.index_node('person|student|Ana')


class _FailingEmbed:
	"""Stands in for EvidenceGraph._embed when the embedding model fails (e.g., the network is down)."""

	def __call__(self, texts):
		raise RuntimeError('The embedding model failed.')


def _indexed_document(graph, id):
	"""Returns the document of the node id in the working collection of graph, as a dict with its description and its embedding,
	or None if it is not there."""
	content = graph._working_collection.get(ids = [id], include = ['documents', 'embeddings'])
	if content['ids'] == []:
		return None
	embedding = list(content['embeddings'][0])
	document = {'description': content['documents'][0], 'embedding': embedding}
	return document


def test_evidence_graph_indexes_a_created_node():
	"""A created node is in the index right away, with its description."""
	graph = _empty_graph()

	graph.create_node('person|student|Ana', 'Ana leads Helios.', 'Ana', _evidence(1.0))

	document = _indexed_document(graph, 'person|student|Ana')
	assert document['description'] == 'Ana leads Helios.'
	assert document['embedding'] == pytest.approx(_fake_embed(['Ana leads Helios.'])[0])


def test_evidence_graph_does_not_index_a_node_below_the_threshold(fake_embed):
	"""A node that is not created because of its score is not in the index, and nothing is embedded."""
	graph = _empty_graph(create_threshold = 0.5)

	graph.create_node('person|student|Ana', 'Ana leads Helios.', 'Ana', _evidence(0.4))

	assert _indexed_document(graph, 'person|student|Ana') is None
	assert fake_embed.texts == []


def test_evidence_graph_indexes_a_merged_node_again_when_its_description_changes():
	"""After a merge that changes the description, the index has the new description and its embedding."""
	graph = _empty_graph()
	graph.create_node('person|student|Ana', 'Ana leads Helios.', 'Ana', _evidence(1.0))

	graph.merge_node('person|student|Ana', 'Ana builds solar cars.', 'Ana', _evidence(1.0))

	document = _indexed_document(graph, 'person|student|Ana')
	assert document['description'] == 'Ana builds solar cars.'
	assert document['embedding'] == pytest.approx(_fake_embed(['Ana builds solar cars.'])[0])


def test_evidence_graph_does_not_embed_a_merge_that_keeps_the_description(fake_embed):
	"""A merge that keeps the description embeds nothing."""
	graph = _empty_graph()
	graph.create_node('person|student|Ana', 'Ana leads Helios.', 'Ana', _evidence(1.0))
	fake_embed.texts.clear()

	graph.merge_node('person|student|Ana', 'Ana leads Helios.', 'Ana García', _evidence(1.0))

	assert fake_embed.texts == []


def test_evidence_graph_does_not_index_a_merge_below_the_threshold(fake_embed):
	"""A merge below the "evidence_threshold" leaves the index as it was and embeds nothing."""
	graph = _empty_graph(evidence_threshold = 0.5)
	graph.create_node('person|student|Ana', 'Ana leads Helios.', 'Ana', _evidence(1.0))
	fake_embed.texts.clear()

	graph.merge_node('person|student|Ana', 'Ana builds solar cars.', 'Ana', _evidence(0.4))

	document = _indexed_document(graph, 'person|student|Ana')
	assert document['description'] == 'Ana leads Helios.'
	assert fake_embed.texts == []


def test_evidence_graph_does_not_create_a_node_when_its_embedding_fails(monkeypatch):
	"""If the embedding fails, the error is raised and the node is neither in the graph nor in the index."""
	graph = _empty_graph()
	monkeypatch.setattr(EvidenceGraph, '_embed', _FailingEmbed())

	with pytest.raises(RuntimeError):
		graph.create_node('person|student|Ana', 'Ana leads Helios.', 'Ana', _evidence(1.0))

	assert 'person|student|Ana' not in graph._graph.networkx
	assert _indexed_document(graph, 'person|student|Ana') is None


def test_evidence_graph_does_not_merge_a_node_when_its_embedding_fails(monkeypatch):
	"""If the embedding fails, the error is raised and the node stays as it was: description, aliases, evidence and merges."""
	graph = _empty_graph()
	graph.create_node('person|student|Ana', 'Ana leads Helios.', 'Ana', _evidence(1.0))
	before = copy.deepcopy(graph._graph.networkx.nodes['person|student|Ana'])
	monkeypatch.setattr(EvidenceGraph, '_embed', _FailingEmbed())

	with pytest.raises(RuntimeError):
		graph.merge_node('person|student|Ana', 'Ana builds solar cars.', 'Ana García', _evidence(0.9))

	document = _indexed_document(graph, 'person|student|Ana')
	assert graph._graph.networkx.nodes['person|student|Ana'] == before
	assert document['description'] == 'Ana leads Helios.'


def test_evidence_graph_creates_a_node():
	"""A new node gets its description, the mention as alias, the editable status, its evidence and no merges."""
	graph = _empty_graph()
	evidence = _evidence(0.7)

	assert graph.create_node('person|Ana', 'Ana leads Helios.', 'Ana', evidence)
	assert graph._graph.networkx.nodes['person|Ana'] == {'description': 'Ana leads Helios.', 'aliases': ['Ana'],
														 'status': NodeStatus.EDITABLE.value, 'evidence': [evidence], 'merges': 0}


@pytest.mark.parametrize('threshold, score', [(0.5, 0.4), (1.1, 1.0)])
def test_evidence_graph_does_not_create_a_node_below_its_threshold(threshold, score):
	"""A node is not created when the model score is below the create threshold; a threshold above 1 never creates one."""
	graph = _empty_graph(create_threshold = threshold)

	assert not graph.create_node('person|Ana', 'Ana leads Helios.', 'Ana', _evidence(score))
	assert 'person|Ana' not in graph._graph.networkx


def test_evidence_graph_does_not_create_a_node_that_exists():
	"""Creating a node whose id is already in the graph is an error."""
	graph = _empty_graph()
	graph.create_node('person|Ana', 'Ana leads Helios.', 'Ana', _evidence(0.7))

	with pytest.raises(ValueError, match = 'already exists'):
		graph.create_node('person|Ana', 'Another Ana.', 'Ana', _evidence(0.9))


def test_evidence_graph_merges_a_node():
	"""A merge appends the evidence, adds a new alias once, sets the description and counts the merge."""
	graph = _empty_graph()
	first = _evidence(0.7, 'source|1')
	second = _evidence(0.8, 'source|2')
	third = _evidence(0.9, 'source|3')
	graph.create_node('person|Ana', 'Ana leads Helios.', 'Ana', first)

	assert graph.merge_node('person|Ana', 'Ana leads Helios since 2024.', 'Ana García', second)
	assert graph.merge_node('person|Ana', 'Ana leads Helios since 2024.', 'Ana García', third)

	node = graph._graph.networkx.nodes['person|Ana']
	assert node['evidence'] == [first, second, third]
	assert node['aliases'] == ['Ana', 'Ana García']
	assert node['description'] == 'Ana leads Helios since 2024.'
	assert node['merges'] == 2


def test_evidence_graph_does_not_merge_below_its_threshold():
	"""Nothing changes in a node when the model score is below the evidence threshold."""
	graph = _empty_graph(evidence_threshold = 0.5)
	graph.create_node('person|Ana', 'Ana leads Helios.', 'Ana', _evidence(0.7))
	before = dict(graph._graph.networkx.nodes['person|Ana'])

	assert not graph.merge_node('person|Ana', 'Another description.', 'Ana García', _evidence(0.4))
	assert graph._graph.networkx.nodes['person|Ana'] == before


def test_evidence_graph_does_not_merge_a_node_that_does_not_exist():
	"""Merging into a node that is not in the graph is an error."""
	graph = _empty_graph()

	with pytest.raises(ValueError, match = 'does not exist'):
		graph.merge_node('person|Ana', 'Ana leads Helios.', 'Ana', _evidence(0.7))


def test_evidence_graph_keeps_the_top_k_evidence_and_merges_anyway():
	"""With a top K, only the K items of evidence with the highest score are kept, in the order they were read, but a merge whose
	evidence is dropped still adds its alias, sets the description and counts."""
	graph = _empty_graph(evidence_top_k = 2)
	middle = _evidence(0.5, 'source|1')
	high = _evidence(0.9, 'source|2')
	low = _evidence(0.1, 'source|3')
	graph.create_node('person|Ana', 'Ana leads Helios.', 'Ana', middle)
	graph.merge_node('person|Ana', 'Ana leads Helios.', 'Ana', high)

	assert graph.merge_node('person|Ana', 'Ana leads Helios since 2024.', 'Ana García', low)

	node = graph._graph.networkx.nodes['person|Ana']
	assert node['evidence'] == [middle, high]
	assert node['aliases'] == ['Ana', 'Ana García']
	assert node['description'] == 'Ana leads Helios since 2024.'
	assert node['merges'] == 2


def _graph_with_nodes(**settings):
	"""Returns an empty EvidenceGraph with the given settings and two nodes, person|Ana and project|Helios."""
	graph = _empty_graph(**settings)
	graph.create_node('person|Ana', 'Ana leads Helios.', 'Ana', _evidence(1.0))
	graph.create_node('project|Helios', 'A project.', 'Helios', _evidence(1.0))
	return graph


def test_evidence_graph_keeps_a_non_editable_node_description():
	"""A non-editable description is returned unchanged without asking the Formalizer."""
	graph = _graph_with_nodes()
	formalizer = Mock()
	graph._formalizer = formalizer
	node = graph._graph.networkx.nodes['person|Ana']
	node['status'] = NodeStatus.NON_EDITABLE.value
	before = copy.deepcopy(node)

	description = graph._update_node_description('person|Ana', 'Ana García', 'Ana leads a research team.')

	assert description == 'Ana leads Helios.'
	formalizer.update_description.assert_not_called()
	assert node == before


def test_evidence_graph_updates_an_editable_node_description():
	"""An editable node asks the Formalizer with its current description, type, mention and paragraph."""
	graph = _graph_with_nodes()
	formalizer = Mock()
	formalizer.update_description.return_value = 'Ana leads Helios and a research team.'
	graph._formalizer = formalizer
	node = graph._graph.networkx.nodes['person|Ana']
	before = copy.deepcopy(node)

	description = graph._update_node_description('person|Ana', 'Ana García', 'Ana leads a research team.')

	assert description == 'Ana leads Helios and a research team.'
	formalizer.update_description.assert_called_once_with({
		'description': 'Ana leads Helios.',
		'mention': 'Ana García',
		'type': 'person',
		'text': 'Ana leads a research team.'
	})
	assert node == before


def test_evidence_graph_creates_an_edge():
	"""A new edge has its relation and its evidence, and its key is built from src, relation and dst."""
	graph = _graph_with_nodes()
	evidence = _evidence(0.7)

	assert graph.create_edge('person|Ana', 'works_on', 'project|Helios', evidence)
	assert graph._graph.networkx.edges['person|Ana', 'project|Helios', 'person|Ana -[works_on]-> project|Helios'] == {
		'relation': 'works_on', 'evidence': [evidence]}


def test_evidence_graph_creates_an_edge_for_every_relation_of_a_pair():
	"""Two relations between the same nodes are two edges."""
	graph = _graph_with_nodes()

	assert graph.create_edge('person|Ana', 'works_on', 'project|Helios', _evidence(0.7))
	assert graph.create_edge('person|Ana', 'works_on|leads', 'project|Helios', _evidence(0.7))
	assert graph._graph.networkx.number_of_edges('person|Ana', 'project|Helios') == 2


@pytest.mark.parametrize('src, dst', [('person|Pedro', 'project|Helios'), ('person|Ana', 'project|Apollo')])
def test_evidence_graph_does_not_create_an_edge_without_its_ends(src, dst):
	"""An edge whose src or dst is not in the graph is discarded, without any error."""
	graph = _graph_with_nodes()

	assert not graph.create_edge(src, 'works_on', dst, _evidence(0.7))
	assert graph._graph.networkx.number_of_edges() == 0


def test_evidence_graph_does_not_create_an_edge_below_its_threshold():
	"""An edge is not created when the model score is below the create threshold."""
	graph = _graph_with_nodes(create_threshold = 0.5)

	assert not graph.create_edge('person|Ana', 'works_on', 'project|Helios', _evidence(0.4))
	assert graph._graph.networkx.number_of_edges() == 0


def test_evidence_graph_does_not_create_an_edge_that_exists():
	"""Creating an edge with the src, relation and dst of an existing one is an error."""
	graph = _graph_with_nodes()
	graph.create_edge('person|Ana', 'works_on', 'project|Helios', _evidence(0.7))

	with pytest.raises(ValueError, match = 'already exists'):
		graph.create_edge('person|Ana', 'works_on', 'project|Helios', _evidence(0.9))


def test_evidence_graph_merges_an_edge():
	"""A merge appends the evidence to the edge."""
	graph = _graph_with_nodes()
	first = _evidence(0.7, 'source|1')
	second = _evidence(0.8, 'source|2')
	graph.create_edge('person|Ana', 'works_on', 'project|Helios', first)

	assert graph.merge_edge('person|Ana', 'works_on', 'project|Helios', second)
	assert graph._graph.networkx.edges['person|Ana', 'project|Helios', 'person|Ana -[works_on]-> project|Helios']['evidence'] == [
		first, second]


def test_evidence_graph_does_not_merge_an_edge_below_its_threshold():
	"""Nothing changes in an edge when the model score is below the evidence threshold."""
	graph = _graph_with_nodes(evidence_threshold = 0.5)
	first = _evidence(0.7)
	graph.create_edge('person|Ana', 'works_on', 'project|Helios', first)

	assert not graph.merge_edge('person|Ana', 'works_on', 'project|Helios', _evidence(0.4))
	assert graph._graph.networkx.edges['person|Ana', 'project|Helios', 'person|Ana -[works_on]-> project|Helios']['evidence'] == [first]


def test_evidence_graph_does_not_merge_an_edge_that_does_not_exist():
	"""Merging into an edge that is not in the graph is an error, also when the pair has an edge of another relation."""
	graph = _graph_with_nodes()
	graph.create_edge('person|Ana', 'works_on', 'project|Helios', _evidence(0.7))

	with pytest.raises(ValueError, match = 'does not exist'):
		graph.merge_edge('person|Ana', 'works_on|leads', 'project|Helios', _evidence(0.7))


def test_evidence_graph_keeps_the_top_k_evidence_of_an_edge():
	"""With a top K, an edge keeps only the K items of evidence with the highest score, in the order they were read."""
	graph = _graph_with_nodes(evidence_top_k = 2)
	middle = _evidence(0.5, 'source|1')
	high = _evidence(0.9, 'source|2')
	low = _evidence(0.1, 'source|3')
	graph.create_edge('person|Ana', 'works_on', 'project|Helios', middle)
	graph.merge_edge('person|Ana', 'works_on', 'project|Helios', high)

	assert graph.merge_edge('person|Ana', 'works_on', 'project|Helios', low)
	assert graph._graph.networkx.edges['person|Ana', 'project|Helios', 'person|Ana -[works_on]-> project|Helios']['evidence'] == [
		middle, high]


def test_evidence_graph_merges_an_edge_of_its_initial_graph(tmp_path):
	"""An edge of the initial graph keeps the id of its file as its key and is found by its src, relation and dst."""
	nodes = [{'id': 'person|student|Noah', 'description': 'A student.'}, {'id': 'project|Helios', 'description': 'A project.'}]
	graph = _loaded_graph(tmp_path, nodes, [('person|student|Noah', 'project|Helios', 'works_on', 'noah_helios')])
	evidence = _evidence(0.7)

	assert graph.merge_edge('person|student|Noah', 'works_on', 'project|Helios', evidence)
	assert graph._graph.networkx.edges['person|student|Noah', 'project|Helios', 'noah_helios']['evidence'] == [evidence]

	with pytest.raises(ValueError, match = 'already exists'):
		graph.create_edge('person|student|Noah', 'works_on', 'project|Helios', _evidence(0.9))


def test_evidence_graph_persists_the_nodes_and_edges_it_creates_and_merges(tmp_path):
	"""The nodes and edges created and merged, with their evidence, are saved in the pickle on close and reloaded as they were."""
	path = tmp_path / 'graphs' / 'evidence.pkl'
	graph = _empty_graph(persistence = {'path': str(path)})
	graph.create_node('person|Ana', 'Ana leads Helios.', 'Ana', _evidence(0.7, 'source|1'))
	graph.create_node('project|Helios', 'A project.', 'Helios', _evidence(0.8, 'source|1'))
	graph.merge_node('person|Ana', 'Ana leads Helios since 2024.', 'Ana García', _evidence(0.9, 'source|2'))
	graph.create_edge('person|Ana', 'works_on', 'project|Helios', _evidence(0.6, 'source|1'))
	graph.merge_edge('person|Ana', 'works_on', 'project|Helios', _evidence(0.5, 'source|2'))
	nodes = dict(graph._graph.networkx.nodes(data = True))
	edges = list(graph._graph.networkx.edges(keys = True, data = True))
	graph.close(True)

	reloaded = _empty_graph(persistence = {'path': str(path)})

	assert reloaded.meta['state'] == reloaded.states.GRAPH_LOADED_OK.value
	assert dict(reloaded._graph.networkx.nodes(data = True)) == nodes
	assert list(reloaded._graph.networkx.edges(keys = True, data = True)) == edges


_SCHOOL_NODES = [{'id': 'person|student|Noah', 'description': 'A student.'}, {'id': 'project|Helios', 'description': 'A project.'}]


def _read_pickle(path):
	"""Returns the NetworkX graph saved in the pickle path."""
	with open(path, 'rb') as f:
		ntx = pickle.load(f)
	return ntx


def _write_pickle(path, ntx):
	"""Saves the NetworkX graph ntx in the pickle path."""
	with open(path, 'wb') as f:
		pickle.dump(ntx, f)


def _saved_graph(directory):
	"""Builds an EvidenceGraph from _SCHOOL_NODES, closes it saving its graph and index, and returns the path of its pickle."""
	path = directory / 'graphs' / 'e_graph.pickle'
	graph = _loaded_graph(directory, _SCHOOL_NODES, persistence = path)
	graph.close(True)
	return path


def _indexed_ids(graph):
	"""Returns the sorted ids of the working collection of graph."""
	ids = graph._working_collection.get()['ids']
	return sorted(ids)


def test_evidence_graph_indexes_its_initial_graph(tmp_path):
	"""When piloted from the initial files, every node is in the index."""
	graph = _loaded_graph(tmp_path, _SCHOOL_NODES)

	assert _indexed_ids(graph) == ['person|student|Noah', 'project|Helios']


def test_evidence_graph_saves_its_index_next_to_its_pickle(tmp_path):
	"""Closing and saving the graph saves its index in <pickle>_index, with every node and the name of the embedding model."""
	_saved_graph(tmp_path)

	client = chromadb.PersistentClient(path = str(tmp_path / 'graphs' / 'e_graph_index'))
	persisted = client.get_collection('nodes')
	assert sorted(persisted.get()['ids']) == ['person|student|Noah', 'project|Helios']
	assert persisted.metadata == {'embedding_model': 'default'}


def test_evidence_graph_loads_its_index_without_embedding_again(tmp_path, fake_embed):
	"""After a close and a reload, the index has the same documents and embeddings, and nothing is embedded again."""
	path = _saved_graph(tmp_path)
	fake_embed.texts.clear()

	reloaded = _loaded_graph(tmp_path, _SCHOOL_NODES, persistence = path)

	document = reloaded._working_collection.get(ids = ['project|Helios'], include = ['documents', 'embeddings'])
	expected_embedding = _fake_embed(['A project.'])[0]
	assert reloaded.meta['state'] == reloaded.states.GRAPH_LOADED_OK.value
	assert _indexed_ids(reloaded) == ['person|student|Noah', 'project|Helios']
	assert document['documents'] == ['A project.']
	assert list(document['embeddings'][0]) == pytest.approx(expected_embedding)
	assert fake_embed.texts == []


def test_evidence_graph_does_not_save_its_index_when_the_graph_is_not_saved(tmp_path):
	"""Closing without saving the graph does not save its index either."""
	path = tmp_path / 'graphs' / 'e_graph.pickle'
	graph = _loaded_graph(tmp_path, _SCHOOL_NODES, persistence = path)

	graph.close(False)

	assert not (tmp_path / 'graphs' / 'e_graph_index').exists()


def test_evidence_graph_without_persistence_does_not_save_its_index(tmp_path):
	"""Without persistence, closing does not create any directory of an index."""
	graph = _loaded_graph(tmp_path, _SCHOOL_NODES)

	graph.close(True)

	assert list(tmp_path.rglob('*_index')) == []


def test_evidence_graph_ignores_an_index_of_another_graph(tmp_path):
	"""When the pickle is deleted and an old index is left, the graph is built from the initial files and so is its index."""
	path = _saved_graph(tmp_path)
	path.unlink()

	graph = _loaded_graph(tmp_path, [{'id': 'person|teacher|Elena', 'description': 'A teacher.'}], persistence = path)

	assert graph.meta['state'] == graph.states.GRAPH_LOADED_OK.value
	assert _indexed_ids(graph) == ['person|teacher|Elena']


def test_evidence_graph_stops_when_its_index_lacks_a_node(tmp_path):
	"""A node of the pickle that is not in the index stops the EvidenceGraph, naming the node and the directory of the index."""
	path = _saved_graph(tmp_path)
	ntx = _read_pickle(path)
	ntx.add_node('person|teacher|Elena', description = 'A teacher.')
	_write_pickle(path, ntx)
	logger = []

	graph = _loaded_graph(tmp_path, _SCHOOL_NODES, persistence = path, logger = logger)

	assert graph.meta['state'] == graph.states.ERR_GRAPH_INIT.value
	assert 'person|teacher|Elena' in logger[-1]['error']
	assert 'e_graph_index' in logger[-1]['error']


def test_evidence_graph_stops_when_its_index_has_an_unknown_node(tmp_path):
	"""A node of the index that is not in the pickle stops the EvidenceGraph, naming the node and the directory of the index."""
	path = _saved_graph(tmp_path)
	ntx = _read_pickle(path)
	ntx.remove_node('project|Helios')
	_write_pickle(path, ntx)
	logger = []

	graph = _loaded_graph(tmp_path, _SCHOOL_NODES, persistence = path, logger = logger)

	assert graph.meta['state'] == graph.states.ERR_GRAPH_INIT.value
	assert 'project|Helios' in logger[-1]['error']
	assert 'e_graph_index' in logger[-1]['error']


def test_evidence_graph_stops_when_its_index_has_another_description(tmp_path):
	"""A node whose description in the index is not the one in the pickle stops the EvidenceGraph, naming the node and the
	directory of the index."""
	path = _saved_graph(tmp_path)
	ntx = _read_pickle(path)
	ntx.nodes['project|Helios']['description'] = 'A solar car.'
	_write_pickle(path, ntx)
	logger = []

	graph = _loaded_graph(tmp_path, _SCHOOL_NODES, persistence = path, logger = logger)

	assert graph.meta['state'] == graph.states.ERR_GRAPH_INIT.value
	assert 'project|Helios' in logger[-1]['error']
	assert 'e_graph_index' in logger[-1]['error']


def test_evidence_graph_rebuilds_its_index_when_it_is_missing(tmp_path, fake_embed):
	"""With a pickle and no directory of the index, every node is indexed and a message is logged."""
	path = _saved_graph(tmp_path)
	shutil.rmtree(tmp_path / 'graphs' / 'e_graph_index')
	fake_embed.texts.clear()
	logger = []

	graph = _loaded_graph(tmp_path, _SCHOOL_NODES, persistence = path, logger = logger)

	assert graph.meta['state'] == graph.states.GRAPH_LOADED_OK.value
	assert _indexed_ids(graph) == ['person|student|Noah', 'project|Helios']
	assert sorted(fake_embed.texts) == ['A project.', 'A student.']
	assert 'e_graph_index' in logger[-1]['message']


def test_evidence_graph_indexes_again_with_another_embedding_model(tmp_path, fake_embed):
	"""Reloading with another embedding model embeds every node again and logs a message that names both models."""
	path = _saved_graph(tmp_path)
	fake_embed.texts.clear()
	logger = []

	graph = _loaded_graph(tmp_path, _SCHOOL_NODES, persistence = path, logger = logger, embedding_model = 'openai/text-embedding-3-small')

	assert graph.meta['state'] == graph.states.GRAPH_LOADED_OK.value
	assert _indexed_ids(graph) == ['person|student|Noah', 'project|Helios']
	assert sorted(fake_embed.texts) == ['A project.', 'A student.']
	assert 'default' in logger[-1]['message']
	assert 'openai/text-embedding-3-small' in logger[-1]['message']


def test_evidence_graph_deletes_its_working_collection_on_close():
	"""After a close, the working collection no longer exists in the in-memory client, which is shared by the process."""
	graph = _empty_graph()
	client = graph._working_client
	name = graph._working_collection.name

	graph.close(False)

	names = [collection.name for collection in client.list_collections()]
	assert name not in names


_SEARCH_NODES = {
	'person|Ana': 'Ana volunteers at the science fair.',
	'person|student|Noah': 'Noah builds solar cars.',
	'person|student|graduate|Mia': 'Mia graduated in physics.',
	'person|teacher|Elena': 'Elena teaches chemistry.',
	'project|Helios': 'Helios is a solar car.'
}


def _searchable_graph(directory, **settings):
	"""Returns an EvidenceGraph with the given settings and the school ontology, piloted until it is ready, with the nodes of
	_SEARCH_NODES."""
	graph, _, _ = _connected_graph(schema = 'searchable', ontology = _school_ontology(directory), **settings)
	graph.pilot(graph.states.READY.value)
	for id, description in _SEARCH_NODES.items():
		mention = id.split('|')[-1]
		graph.create_node(id, description, mention, _evidence(1.0))
	return graph


def _candidate_ids(candidates):
	"""Returns the sorted ids of a list of candidates."""
	ids = [candidate['id'] for candidate in candidates]
	return sorted(ids)


def test_evidence_graph_finds_the_node_of_a_paragraph(tmp_path):
	"""The first candidate of a paragraph is the node whose description shares its words."""
	graph = _searchable_graph(tmp_path)

	candidates = graph.search_candidates('Noah builds solar cars for the fair.', 'person|student')

	assert candidates[0]['id'] == 'person|student|Noah'


def test_evidence_graph_returns_candidates_sorted_by_distance(tmp_path):
	"""Every candidate has the id of a node and its distance, from the closest to the farthest."""
	graph = _searchable_graph(tmp_path)

	candidates = graph.search_candidates('Noah builds solar cars for the fair.', 'person|student')

	distances = [candidate['distance'] for candidate in candidates]
	assert all(set(candidate) == {'id', 'distance'} for candidate in candidates)
	assert distances == sorted(distances)


def test_evidence_graph_returns_at_most_the_top_n_candidates(tmp_path):
	"""With a "search_top_n" of 2 and more nodes of a compatible type, there are 2 candidates."""
	graph = _searchable_graph(tmp_path, search_top_n = 2)

	candidates = graph.search_candidates('Noah builds solar cars for the fair.', 'person|student')

	assert len(candidates) == 2


def test_evidence_graph_finds_a_created_node_right_away(tmp_path):
	"""A node created with create_node is a candidate in the next search."""
	graph = _searchable_graph(tmp_path)
	graph.create_node('person|Lea', 'Lea paints murals.', 'Lea', _evidence(1.0))

	candidates = graph.search_candidates('Lea paints murals in town.', 'person')

	assert candidates[0]['id'] == 'person|Lea'


def test_evidence_graph_searches_the_root_of_the_type(tmp_path):
	"""With "root", a mention of a student finds every person, including the sibling teacher, and no project."""
	graph = _searchable_graph(tmp_path, search_type = 'root')

	candidates = graph.search_candidates('Noah builds solar cars for the fair.', 'person|student')

	assert _candidate_ids(candidates) == ['person|Ana', 'person|student|Noah', 'person|student|graduate|Mia', 'person|teacher|Elena']


def test_evidence_graph_searches_the_compatible_types(tmp_path):
	"""With "compatible", a mention of a student finds persons, students and graduates (its ancestor, its type and its descendant),
	but not the sibling teacher nor a project."""
	graph = _searchable_graph(tmp_path, search_type = 'compatible')

	candidates = graph.search_candidates('Noah builds solar cars for the fair.', 'person|student')

	assert _candidate_ids(candidates) == ['person|Ana', 'person|student|Noah', 'person|student|graduate|Mia']


def test_evidence_graph_searches_every_node(tmp_path):
	"""With "all", a mention finds the nodes of every type."""
	graph = _searchable_graph(tmp_path, search_type = 'all')

	candidates = graph.search_candidates('Noah builds solar cars for the fair.', 'person|student')

	assert _candidate_ids(candidates) == sorted(_SEARCH_NODES)


def test_evidence_graph_finds_no_candidates_in_an_empty_graph():
	"""An empty graph has no candidates, and searching it is not an error."""
	graph = _empty_graph()

	candidates = graph.search_candidates('Noah builds solar cars.', 'person|student')

	assert candidates == []


# if __name__ == "__main__":
# 	pytest.main([__file__])
