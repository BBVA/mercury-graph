import os, requests

from mercury.graph.evidence import Decider, DeciderState
from mercury.graph.evidence.agentic import AgenticRunInvalidRequest, AgenticRunInvalidState
from .match_node_laya_decider import MatchNodeSystemOnePrompter


class MatchNodeJevDecider(Decider):
	""" A [`Decider`][mercury.graph.evidence.Decider] intended to answer `match_node` using the remote Jev API.

	This answers a yes/no question MATCH_NODE (decide whether a mention is a known instance).

	Its configuration (`extra_args`) is:

	- "description" (optional): exposed in the metadata of the Decider.
	- "url" (mandatory): the URL of the Jev API (e.g., "https://api.typesafe.ai/v1/systemone").
	- "api_key_storage" (mandatory): where the API key should be obtained. Set this to "env:JEV_API_KEY" to use the
	  `JEV_API_KEY` environment variable; keep the key itself out of the configuration.
	- "threshold" (optional): the score from which the mention is considered the known instance (0.5 by default).

	The environment variable must contain a valid key accepted by the API, and the machine running this Decider must have HTTPS access
	to the configured URL.

	Args:
		schema (str): a schema (a unique name) to use for the Decider's ID.
		extra_args (dict): the configuration for the Decider.
		endpoint (Agentic): an optional Endpoint. It becomes part of the Decider's ID and is available via `self.endpoint`. If not
			provided, the Decider becomes its own Endpoint.
		logger (list): an optional logger to use for logging events. It must provide an `append()` method to add new events.
	"""

	def __init__(self, schema, extra_args, endpoint = None, logger = None):
		super().__init__(schema, extra_args, endpoint = endpoint, logger = logger)

		self.question = 'MATCH_NODE'

		self.headers = None
		self.json	 = {'model': 'jev-latest',
		                'questions': {
							'same': {
								'type': 'noul',
								'instructions': 'Does the mention refer to the same real-world entity as the known instance?',
								'criteria': {
									'true': 'the mention refers to the known instance',
									'false': 'the mention refers to a different entity'
								}
							}
						}}

		self.threshold = self.conf.get('threshold', 0.5)

		self._meta_ = self._meta()	# Must be called again after setting self.question to update the capability.


	def _run(self, request):
		""" Answers `match_node` with the arguments of the request.

			(See [`Agentic.run()`][mercury.graph.evidence.Agentic.run].)
		"""

		name = request.get('name', None)
		capability = self.meta['capabilities'][0]['function']['name']
		if name != capability:
			self.log_error('Decider %s does not have a function named "%s".' % (self.id, name))
			raise AgenticRunInvalidRequest

		if self.headers is None:
			self._build_headers()

			if self.headers is None:
				self.log_error('Decider %s is not ready.' % (self.id))
				raise AgenticRunInvalidState

		answer = self._answer(request['arguments'])

		return {'finish_reason': 'stop', 'message': answer}


	def _dry_run(self, request):
		""" Simulates running the Decider with the given request.

			(See [`Agentic.dry_run()`][mercury.graph.evidence.Agentic.dry_run].)

		## NOTE:

		The Endpoint takes care of validating the request according to the capabilities exposed by the Decider. It is not necessary to
		validate again here. This method is provided as a requirement of the Agentic interface.
		"""

		return {'status': 0, 'description': 'Valid request.'}


	def _answer(self, arguments):
		""" This is the actual API call to the Jev API.

		Args:
			arguments (dict): the arguments of `match_node`: the `node` (the known instance), the `mention` and, optionally, the
				`context`.

		Returns:
			(dict): the answer of the API, with the score and whether the mention is the known instance.
		"""

		json = self.json.copy()
		json['state'] = MatchNodeSystemOnePrompter.create_state(arguments)

		response = requests.post(self.conf['url'], headers = self.headers, json = json, timeout = 30)

		response.raise_for_status()
		result = response.json()

		score = float(result['answers']['same']['noul'])

		return {'score': score, 'same': score >= self.threshold}


	def _build_headers(self):
		""" Creates the attribute `self.headers` if the API KEY is successfully retrieved from the environment variable. """

		storage = self.conf.get('api_key_storage', None)
		if storage is None:
			self.log_error('Missing "api_key_storage" in the configuration of the Decider.')

			return

		prefix, _, key = storage.partition(':')
		if prefix != 'env':
			self.log_error('Invalid "api_key_storage" in the configuration of the Decider: it must be "env:<name>".')

			return

		api_key = os.environ.get(key, None)
		if api_key is None:
			self.log_error('Missing environment variable "%s" for the API key of the Decider.' % key)

			return

		self.headers = {'Authorization': 'Bearer %s' % api_key, 'Content-Type': 'application/json'}
